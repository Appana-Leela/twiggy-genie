"""Shared user-owned cart service with Decimal pricing, safety validation & invalidation."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ConflictError, NotFoundError
from app.models.cart import Cart
from app.models.catalog import Dish, Restaurant
from app.models.user import UserAddress
from app.repositories.cart_repository import CartRepository
from app.repositories.catalog_repository import CatalogRepository
from app.repositories.user_repository import UserRepository
from app.schemas.commerce import (
    CartItemSchema,
    CartSchema,
    DeliveryEstimateSchema,
    DishSafetySchema,
    PricingBreakdownSchema,
)
from app.services.eta_service import calculate_eta, resolve_fallback_coordinates
from app.services.safety_service import SafetyService


class CartService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.cart_repo = CartRepository(session)
        self.catalog_repo = CatalogRepository(session)
        self.user_repo = UserRepository(session)

    def _get_user_diet_and_allergens(self, user_id: uuid.UUID) -> tuple[str, list[str]]:
        profile = self.user_repo.get_profile(user_id=user_id)
        if profile is None:
            return "veg", []
        return profile.diet, list(profile.allergens or [])

    def resolve_delivery_address(
        self,
        *,
        user_id: uuid.UUID,
        address_id: uuid.UUID | None,
        fallback_city: str | None,
    ) -> tuple[UserAddress | None, dict[str, Any]]:
        if address_id is not None:
            addr = self.user_repo.get_address_for_user(user_id=user_id, address_id=address_id)
            if addr is None:
                raise NotFoundError("Delivery address not found.", code="ADDRESS_NOT_FOUND")
            return addr, {
                "id": str(addr.id),
                "label": addr.label,
                "line1": addr.line1,
                "city": addr.city,
                "pincode": addr.pincode,
                "lat": float(addr.lat),
                "lng": float(addr.lng),
            }

        addresses = self.user_repo.list_addresses(user_id=user_id)
        if addresses:
            addr = next((a for a in addresses if a.is_default), addresses[0])
            return addr, {
                "id": str(addr.id),
                "label": addr.label,
                "line1": addr.line1,
                "city": addr.city,
                "pincode": addr.pincode,
                "lat": float(addr.lat),
                "lng": float(addr.lng),
            }

        profile = self.user_repo.get_profile(user_id=user_id)
        city = (profile.default_city if profile else None) or fallback_city or "Bengaluru"
        coords = resolve_fallback_coordinates(city) or resolve_fallback_coordinates("Bengaluru")
        assert coords is not None
        return None, {
            "id": None,
            "label": "Deterministic City Fallback",
            "line1": f"{city} City Center",
            "city": city,
            "pincode": None,
            "lat": coords[0],
            "lng": coords[1],
        }

    def build_cart_schema(
        self,
        *,
        user_id: uuid.UUID,
        cart: Cart | None,
        address_id: uuid.UUID | None = None,
    ) -> CartSchema:
        if cart is None or not cart.items:
            zero_pricing = PricingBreakdownSchema(**self.settings.pricing.calculate(Decimal(0)))
            return CartSchema(
                cart_id=cart.id if cart else None,
                version=cart.version if cart else 0,
                restaurant_id=None,
                restaurant_name=None,
                restaurant_is_open=None,
                items=[],
                pricing=zero_pricing,
                eta=None,
                is_valid=True,
                validation_errors=[],
            )

        diet, allergens = self._get_user_diet_and_allergens(user_id)
        dish_ids = [ci.dish_id for ci in cart.items]
        dishes_by_id: dict[str, Dish] = self.catalog_repo.get_dishes_by_ids(dish_ids)
        restaurant: Restaurant | None = (
            self.catalog_repo.get_restaurant(cart.restaurant_id) if cart.restaurant_id else None
        )

        validation_errors: list[str] = []
        if restaurant is None:
            validation_errors.append("Cart restaurant could not be found.")
        elif not restaurant.is_open:
            validation_errors.append(
                f"Restaurant '{restaurant.name}' ({restaurant.id}) is closed and cannot accept orders."
            )

        item_schemas: list[CartItemSchema] = []
        subtotal_dec = Decimal(0)
        max_prep = 0

        for ci in sorted(cart.items, key=lambda x: x.dish_id):
            dish = dishes_by_id.get(ci.dish_id)
            if dish is None:
                validation_errors.append(f"Dish '{ci.dish_id}' no longer exists.")
                continue
            if not dish.is_available:
                validation_errors.append(f"Dish '{dish.name}' ({dish.id}) is unavailable.")

            safety = SafetyService.evaluate_dish(dish, diet=diet, allergens=allergens)
            if not safety.is_safe:
                validation_errors.extend(safety.reasons)

            live_price = Decimal(dish.price)
            snapshot_price = Decimal(ci.unit_price_snapshot)
            if live_price != snapshot_price:
                validation_errors.append(
                    f"Price changed for '{dish.name}' ({dish.id}): was ₹{snapshot_price}, now ₹{live_price}."
                )
            line_total = live_price * Decimal(ci.quantity)
            subtotal_dec += line_total
            max_prep = max(max_prep, dish.prep_minutes)

            item_schemas.append(
                CartItemSchema(
                    dish_id=dish.id,
                    name=dish.name,
                    veg_type=dish.veg_type,
                    jain_friendly=dish.jain_friendly,
                    spice_level=dish.spice_level,
                    allergens=list(dish.allergens) if dish.allergens is not None else None,
                    unit_price=snapshot_price,
                    live_unit_price=live_price,
                    quantity=ci.quantity,
                    line_total=line_total,
                    prep_minutes=dish.prep_minutes,
                    is_available=dish.is_available,
                    safety=DishSafetySchema(
                        is_safe=safety.is_safe,
                        diet_ok=safety.diet_ok,
                        allergen_ok=safety.allergen_ok,
                        matched_allergens=list(safety.matched_allergens),
                        allergen_info_missing=safety.allergen_info_missing,
                        reasons=list(safety.reasons),
                    ),
                )
            )

        pricing = PricingBreakdownSchema(**self.settings.pricing.calculate(subtotal_dec))

        eta_schema: DeliveryEstimateSchema | None = None
        if restaurant is not None and item_schemas:
            _addr, addr_snap = self.resolve_delivery_address(
                user_id=user_id,
                address_id=address_id,
                fallback_city=restaurant.city,
            )
            est = calculate_eta(
                restaurant_lat=float(restaurant.lat),
                restaurant_lng=float(restaurant.lng),
                delivery_lat=float(addr_snap["lat"]),
                delivery_lng=float(addr_snap["lng"]),
                prep_minutes=max_prep,
            )
            eta_schema = DeliveryEstimateSchema(
                distance_km=est.distance_km,
                prep_minutes=est.prep_minutes,
                travel_minutes=est.travel_minutes,
                dispatch_buffer_minutes=est.dispatch_buffer_minutes,
                estimated_eta_minutes=est.estimated_eta_minutes,
                is_estimate=True,
            )

        return CartSchema(
            cart_id=cart.id,
            version=cart.version,
            restaurant_id=restaurant.id if restaurant else cart.restaurant_id,
            restaurant_name=restaurant.name if restaurant else None,
            restaurant_is_open=restaurant.is_open if restaurant else None,
            items=item_schemas,
            pricing=pricing,
            eta=eta_schema,
            is_valid=len(validation_errors) == 0,
            validation_errors=validation_errors,
        )

    def get_cart(self, *, user_id: uuid.UUID) -> CartSchema:
        cart = self.cart_repo.get_active_cart(user_id=user_id)
        return self.build_cart_schema(user_id=user_id, cart=cart)

    def add_item(self, *, user_id: uuid.UUID, dish_id: str, quantity: int) -> CartSchema:
        dish = self.catalog_repo.get_dish(dish_id)
        if dish is None:
            raise NotFoundError(f"Dish '{dish_id}' not found.", code="DISH_NOT_FOUND")
        restaurant = self.catalog_repo.get_restaurant(dish.restaurant_id)
        if restaurant is None:
            raise NotFoundError("Restaurant not found.", code="RESTAURANT_NOT_FOUND")

        SafetyService.ensure_restaurant_open(restaurant)
        SafetyService.ensure_dish_available(dish)
        diet, allergens = self._get_user_diet_and_allergens(user_id)
        SafetyService.ensure_dish_safe(dish, diet=diet, allergens=allergens)

        cart = self.cart_repo.get_or_create_active_cart(user_id=user_id)
        if cart.restaurant_id is not None and cart.restaurant_id != restaurant.id and cart.items:
            raise ConflictError(
                f"Your cart already contains items from restaurant '{cart.restaurant_id}'. "
                "Clear your cart before adding dishes from another restaurant.",
                code="MULTIPLE_RESTAURANTS_NOT_ALLOWED",
            )

        cart.restaurant_id = restaurant.id
        existing = self.cart_repo.get_item(cart_id=cart.id, dish_id=dish.id)
        if existing is not None:
            new_qty = existing.quantity + quantity
            if new_qty > 50:
                raise ConflictError("Maximum quantity per dish is 50.", code="MAX_QUANTITY_EXCEEDED")
            existing.quantity = new_qty
            existing.unit_price_snapshot = dish.price
        else:
            self.cart_repo.add_item(
                cart=cart,
                dish_id=dish.id,
                quantity=quantity,
                unit_price=dish.price,
            )

        self.cart_repo.bump_version_and_invalidate_confirmations(user_id=user_id, cart=cart)
        self.session.commit()
        refreshed = self.cart_repo.get_active_cart(user_id=user_id)
        return self.build_cart_schema(user_id=user_id, cart=refreshed)

    def update_item_quantity(
        self,
        *,
        user_id: uuid.UUID,
        dish_id: str,
        quantity: int,
    ) -> CartSchema:
        cart = self.cart_repo.get_active_cart(user_id=user_id, for_update=True)
        if cart is None:
            raise NotFoundError("Active cart not found.", code="CART_NOT_FOUND")
        item = self.cart_repo.get_item(cart_id=cart.id, dish_id=dish_id)
        if item is None:
            raise NotFoundError(f"Dish '{dish_id}' is not in your cart.", code="CART_ITEM_NOT_FOUND")

        if quantity == 0:
            self.cart_repo.delete_item(cart=cart, dish_id=dish_id)
            self.session.expire(cart, ["items"])
            if not cart.items:
                cart.restaurant_id = None
        else:
            dish = self.catalog_repo.get_dish(dish_id)
            if dish is None:
                raise NotFoundError(f"Dish '{dish_id}' not found.", code="DISH_NOT_FOUND")
            restaurant = self.catalog_repo.get_restaurant(dish.restaurant_id)
            if restaurant is None:
                raise NotFoundError("Restaurant not found.", code="RESTAURANT_NOT_FOUND")
            SafetyService.ensure_restaurant_open(restaurant)
            SafetyService.ensure_dish_available(dish)
            diet, allergens = self._get_user_diet_and_allergens(user_id)
            SafetyService.ensure_dish_safe(dish, diet=diet, allergens=allergens)
            item.quantity = quantity
            item.unit_price_snapshot = dish.price

        self.cart_repo.bump_version_and_invalidate_confirmations(user_id=user_id, cart=cart)
        self.session.commit()
        refreshed = self.cart_repo.get_active_cart(user_id=user_id)
        return self.build_cart_schema(user_id=user_id, cart=refreshed)

    def remove_item(self, *, user_id: uuid.UUID, dish_id: str) -> CartSchema:
        return self.update_item_quantity(user_id=user_id, dish_id=dish_id, quantity=0)

    def clear_cart(self, *, user_id: uuid.UUID) -> CartSchema:
        cart = self.cart_repo.get_active_cart(user_id=user_id, for_update=True)
        if cart is None:
            return self.build_cart_schema(user_id=user_id, cart=None)
        self.cart_repo.clear_items(cart=cart)
        self.cart_repo.bump_version_and_invalidate_confirmations(user_id=user_id, cart=cart)
        self.session.commit()
        refreshed = self.cart_repo.get_active_cart(user_id=user_id)
        return self.build_cart_schema(user_id=user_id, cart=refreshed)

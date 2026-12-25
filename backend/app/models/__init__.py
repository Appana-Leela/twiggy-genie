"""ORM model registry — imported by Alembic so all 15 tables are tracked."""

from app.models.cart import Cart, CartItem
from app.models.catalog import Dish, Restaurant
from app.models.conversation import Conversation, Message
from app.models.order import Order, OrderConfirmation, OrderEvent, OrderItem
from app.models.user import AuthSession, User, UserAddress, UserPreference, UserProfile

__all__ = [
    "AuthSession",
    "Cart",
    "CartItem",
    "Conversation",
    "Dish",
    "Message",
    "Order",
    "OrderConfirmation",
    "OrderEvent",
    "OrderItem",
    "Restaurant",
    "User",
    "UserAddress",
    "UserPreference",
    "UserProfile",
]

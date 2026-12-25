"""Enable PostgreSQL Row Level Security (RLS) and Supabase owner policies on all 15 tables.

IMPORTANT SECURITY NOTE:
The FastAPI backend connects using a privileged PostgreSQL / Supabase `service_role`
connection, which BYPASSES PostgreSQL RLS. RLS is therefore a defense-in-depth layer
protecting direct Supabase client/PostgREST/Realtime access using user JWTs.
Backend repositories MUST still explicitly filter every user-owned query by `user_id`.

Sensitive tables (`orders`, `order_items`, `order_events`, `order_confirmations`,
`carts`, `cart_items`, `messages`, `auth_sessions`, `users`) allow SELECT only for
the owning authenticated Supabase user — all writes go strictly through the backend.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-25
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALL_TABLES: tuple[str, ...] = (
    "users",
    "user_profiles",
    "user_addresses",
    "restaurants",
    "dishes",
    "carts",
    "cart_items",
    "orders",
    "order_items",
    "order_confirmations",
    "order_events",
    "auth_sessions",
    "conversations",
    "messages",
    "user_preferences",
)

OWNER_SELECT_ONLY_TABLES: tuple[str, ...] = (
    "user_profiles",
    "carts",
    "orders",
    "order_confirmations",
    "order_events",
    "auth_sessions",
    "messages",
)

OWNER_RW_TABLES: tuple[str, ...] = (
    "user_addresses",
    "user_preferences",
    "conversations",
)


def _owner_predicate(table_user_col: str) -> str:
    return (
        "EXISTS ("
        "SELECT 1 FROM public.users u "
        f"WHERE u.id = {table_user_col} "
        "AND u.supabase_user_id IS NOT NULL "
        "AND u.supabase_user_id = auth.uid()"
        ")"
    )


def upgrade() -> None:
    for table in ALL_TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;")

    # Supabase-specific policies (skipped cleanly on plain local PostgreSQL without auth.uid()).
    statements: list[str] = [
        # Public read-only catalog
        'CREATE POLICY "restaurants_public_read" ON public.restaurants FOR SELECT USING (true);',
        'CREATE POLICY "dishes_public_read" ON public.dishes FOR SELECT USING (true);',
        # users: owner can read own row only
        (
            'CREATE POLICY "users_owner_select" ON public.users FOR SELECT '
            "USING (supabase_user_id IS NOT NULL AND supabase_user_id = auth.uid());"
        ),
        # user_profiles: owner can also update their own profile preferences via Supabase client if enabled
        (
            'CREATE POLICY "user_profiles_owner_update" ON public.user_profiles FOR UPDATE '
            f"USING ({_owner_predicate('user_profiles.user_id')}) "
            f"WITH CHECK ({_owner_predicate('user_profiles.user_id')});"
        ),
        # cart_items: SELECT only via parent cart ownership
        (
            'CREATE POLICY "cart_items_owner_select" ON public.cart_items FOR SELECT '
            "USING (EXISTS ("
            "SELECT 1 FROM public.carts c JOIN public.users u ON u.id = c.user_id "
            "WHERE c.id = cart_items.cart_id "
            "AND u.supabase_user_id IS NOT NULL "
            "AND u.supabase_user_id = auth.uid()"
            "));"
        ),
        # order_items: SELECT only via parent order ownership
        (
            'CREATE POLICY "order_items_owner_select" ON public.order_items FOR SELECT '
            "USING (EXISTS ("
            "SELECT 1 FROM public.orders o JOIN public.users u ON u.id = o.user_id "
            "WHERE o.id = order_items.order_id "
            "AND u.supabase_user_id IS NOT NULL "
            "AND u.supabase_user_id = auth.uid()"
            "));"
        ),
    ]

    for table in OWNER_SELECT_ONLY_TABLES:
        pred = _owner_predicate(f"{table}.user_id")
        statements.append(
            f'CREATE POLICY "{table}_owner_select" ON public.{table} FOR SELECT USING ({pred});'
        )

    for table in OWNER_RW_TABLES:
        pred = _owner_predicate(f"{table}.user_id")
        statements.append(
            f'CREATE POLICY "{table}_owner_select" ON public.{table} FOR SELECT USING ({pred});'
        )
        statements.append(
            f'CREATE POLICY "{table}_owner_insert" ON public.{table} FOR INSERT WITH CHECK ({pred});'
        )
        statements.append(
            f'CREATE POLICY "{table}_owner_update" ON public.{table} FOR UPDATE '
            f"USING ({pred}) WITH CHECK ({pred});"
        )
        statements.append(
            f'CREATE POLICY "{table}_owner_delete" ON public.{table} FOR DELETE USING ({pred});'
        )

    joined = "\n        ".join(statements)
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM pg_proc p
                JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = 'auth' AND p.proname = 'uid'
            ) THEN
                {joined}
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    policies: list[tuple[str, str]] = [
        ("restaurants", "restaurants_public_read"),
        ("dishes", "dishes_public_read"),
        ("users", "users_owner_select"),
        ("user_profiles", "user_profiles_owner_update"),
        ("cart_items", "cart_items_owner_select"),
        ("order_items", "order_items_owner_select"),
    ]
    for table in OWNER_SELECT_ONLY_TABLES:
        policies.append((table, f"{table}_owner_select"))
    for table in OWNER_RW_TABLES:
        for suffix in ("select", "insert", "update", "delete"):
            policies.append((table, f"{table}_owner_{suffix}"))

    for table, policy in policies:
        op.execute(f'DROP POLICY IF EXISTS "{policy}" ON public.{table};')

    for table in ALL_TABLES:
        op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY;")

CREATE TABLE IF NOT EXISTS categories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug STRING NOT NULL UNIQUE,
    name STRING NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS product_master (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sku STRING NOT NULL UNIQUE,
    name STRING NOT NULL,
    description STRING,
    category_id UUID NOT NULL REFERENCES categories(id),
    price_cents INT8 NOT NULL CHECK (price_cents >= 0),
    currency STRING NOT NULL DEFAULT 'USD' CHECK (currency = 'USD'),
    attributes JSONB NOT NULL DEFAULT '{}',
    status STRING NOT NULL CHECK (status IN ('draft', 'active', 'archived')),
    version INT8 NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS idx_product_master_active_category_price
    ON product_master (category_id, price_cents, id)
    WHERE status = 'active' AND deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_product_master_active_category_updated
    ON product_master (category_id, updated_at DESC, id)
    WHERE status = 'active' AND deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_product_master_active_price
    ON product_master (price_cents, id)
    WHERE status = 'active' AND deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS idempotency_keys (
    key STRING PRIMARY KEY,
    product_id UUID NOT NULL REFERENCES product_master(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_idempotency_keys_expires_at ON idempotency_keys (expires_at);

INSERT INTO categories (id, slug, name) VALUES
    ('11111111-1111-1111-1111-111111111111', 'footwear', 'Footwear'),
    ('22222222-2222-2222-2222-222222222222', 'apparel', 'Apparel'),
    ('33333333-3333-3333-3333-333333333333', 'accessories', 'Accessories')
ON CONFLICT (slug) DO NOTHING;

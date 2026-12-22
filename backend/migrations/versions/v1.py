from alembic import op

revision = "v1"
down_revision = None


def upgrade():
    op.execute("""
    create table restaurants (
      id varchar(4) primary key, name text not null, city text not null, cuisine text not null,
      description text not null, lat float8 not null, lng float8 not null, rating float8 not null,
      open_hours text not null, is_open boolean not null, price_band smallint check(price_band between 1 and 4)
    );
    create index restaurant_city on restaurants(city,is_open);
    create table dishes (
      id varchar(5) primary key, restaurant_id varchar(4) not null references restaurants,
      name text not null, veg_type text not null check(veg_type in ('veg','egg','nonveg')),
      jain_friendly boolean not null, spice_level smallint not null check(spice_level between 0 and 5),
      allergens text[] not null, price int not null check(price>0), prep_minutes int not null, rating float8 not null
    );
    create index menu on dishes(restaurant_id);
    create table users (
      id uuid primary key default gen_random_uuid(), email text unique not null,
      name text not null, password_hash text not null, verified boolean not null default false,
      created timestamptz default now()
    );
    create table credentials (
      digest text primary key, owner uuid not null references users on delete cascade,
      kind text not null, scope text not null default '', expires timestamptz not null, touched timestamptz default now()
    );
    create index owner_tokens on credentials(owner,kind);
    create table attempts (key text primary key, hits int not null, until_at timestamptz not null);
    create table profiles (
      owner uuid primary key references users on delete cascade,
      diet text not null default 'any', allergens text[] not null default '{}', budget int check(budget>0),
      address_id uuid, extra jsonb not null default '{}'
    );
    create table addresses (
      id uuid primary key default gen_random_uuid(), owner uuid not null references users on delete cascade,
      label text not null, city text not null, lat float8 not null, lng float8 not null,
      unique(owner,id)
    );
    alter table profiles add foreign key(owner,address_id) references addresses(owner,id);
    create table carts (
      owner uuid primary key references users on delete cascade, version bigint not null default 0
    );
    create table cart_items (
      owner uuid references carts on delete cascade, dish_id varchar(5) references dishes,
      quantity int not null check(quantity between 1 and 99), primary key(owner,dish_id)
    );
    create table confirmations (
      id uuid primary key default gen_random_uuid(),owner uuid not null references users on delete cascade,
      quote jsonb not null, approvals int not null default 0, required int not null,
      expires timestamptz not null default now()+interval '5 minutes', status text not null default 'pending',
      unique(owner,id)
    );
    create unique index one_review on confirmations(owner) where status='pending';
    create table orders (
      id uuid primary key default gen_random_uuid(), owner uuid not null references users on delete cascade,
      confirmation_id uuid unique not null, restaurant_id varchar(4) not null references restaurants,
      address_snapshot jsonb not null, total int not null, minutes int not null, created timestamptz not null default now(),
      cancelled boolean not null default false, foreign key(owner,confirmation_id) references confirmations(owner,id)
    );
    create index order_history on orders(owner,created desc);
    create table order_items (
      order_id uuid references orders on delete cascade, dish_id varchar(5) references dishes,
      item jsonb not null, primary key(order_id,dish_id)
    );
    create table conversations (
      owner uuid primary key references users on delete cascade,
      picks jsonb not null default '[]', messages jsonb not null default '[]'
    );
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup to roll back the initial schema.")

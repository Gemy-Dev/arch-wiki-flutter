-- orders
create table public.orders (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id),
  status text not null default 'pending',
  total numeric(10,2),
  created_at timestamptz default now(),
  constraint status_ck check (status in ('pending','paid','cancelled'))
);
alter table public.orders enable row level security;
create policy "Users read own orders" on public.orders for select to authenticated using ( auth.uid() = user_id );
create policy "Users update own orders" on public.orders for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create table order_items (id bigint generated always as identity primary key, order_id uuid references orders(id), qty int);
create policy "anyone insert" on order_items for insert with check (true);
create or replace function public.restock_items(order_id uuid) returns void language plpgsql security definer as $$
begin
  update products set stock = stock + 1; -- ; inside body
end;
$$;
create trigger on_order_paid after update on public.orders for each row execute function public.restock_items();
insert into storage.buckets (id, name, public) values ('receipts', 'receipts', false), ('avatars','avatars', true);

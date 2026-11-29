Deno.serve(async (req) => {
  const key = Deno.env.get('PAYMOB_API_KEY');
  const admin = createClient(Deno.env.get('SUPABASE_URL')!, Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!);
  await admin.from('orders').update({status:'paid'});
  return new Response('ok');
});

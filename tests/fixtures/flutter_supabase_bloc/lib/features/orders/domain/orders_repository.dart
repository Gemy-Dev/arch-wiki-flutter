abstract class OrdersRepository {
  Future<List<OrderModel>> fetchOrders();
  Future<void> cancel(String id);
}

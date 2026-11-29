import 'package:flutter_bloc/flutter_bloc.dart';
class OrdersCubit extends Cubit<OrdersState> {
  final OrdersRepository _repo;
  OrdersCubit(this._repo) : super(const OrdersState.initial());
  Future<void> load() async { emit(OrdersState.loaded(await _repo.fetchOrders())); }
  Future<void> cancel(String id) async { await _repo.cancel(id); }
}
@freezed
class OrdersState with _$OrdersState {
  const factory OrdersState.initial() = _Initial;
  const factory OrdersState.loaded(List<OrderModel> orders) = _Loaded;
}

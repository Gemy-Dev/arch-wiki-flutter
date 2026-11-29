class CartController extends GetxController {
  final ApiService api = Get.find();
  final items = <String>[].obs;
  Future<void> fetch() async { items.value = await api.cart(); }
}

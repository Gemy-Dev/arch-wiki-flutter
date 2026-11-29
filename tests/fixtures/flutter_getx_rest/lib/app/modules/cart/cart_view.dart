class CartView extends GetView<CartController> {
  const CartView({super.key});
  @override
  Widget build(BuildContext context) => TextButton(onPressed: () => Get.toNamed('/checkout'), child: Obx(() => Text('${controller.items.length}')));
}
class CheckoutView extends StatelessWidget { @override Widget build(BuildContext c) => const SizedBox(); }

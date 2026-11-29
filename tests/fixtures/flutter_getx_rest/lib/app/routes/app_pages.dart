class AppPages {
  static final routes = [
    GetPage(name: Routes.CART, page: () => const CartView(), binding: CartBinding()),
    GetPage(name: '/checkout', page: () => CheckoutView()),
  ];
}

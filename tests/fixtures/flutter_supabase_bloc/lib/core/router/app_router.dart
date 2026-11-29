import 'package:go_router/go_router.dart';
// GoRoute(path: '/commented', builder: (c, s) => const Nope())
final router = GoRouter(
  routes: [
    GoRoute(
      path: '/',
      builder: (context, state) => const OrdersScreen(),
      routes: [
        GoRoute(path: 'orders/:id', name: 'orderDetails', builder: (context, state) => OrderDetailsScreen(id: state.pathParameters['id']!)),
      ],
    ),
    GoRoute(path: '/login', builder: (context, state) => const LoginPage()),
  ],
);

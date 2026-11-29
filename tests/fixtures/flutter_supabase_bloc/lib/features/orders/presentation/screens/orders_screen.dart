import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
class OrdersScreen extends StatelessWidget {
  const OrdersScreen({super.key});
  @override
  Widget build(BuildContext context) {
    return BlocProvider(
      create: (_) => OrdersCubit(getIt<OrdersRepository>())..load(),
      child: BlocBuilder<OrdersCubit, OrdersState>(builder: (context, state) {
        return ListView(children: [ListTile(onTap: () => context.go('/orders/42'))]);
      }),
    );
  }
}
class _OrderTile extends StatelessWidget { const _OrderTile(); @override Widget build(BuildContext c) => const SizedBox(); }

import 'package:flutter/material.dart';
class OrderDetailsScreen extends StatefulWidget {
  final String id;
  const OrderDetailsScreen({super.key, required this.id});
  @override
  State<OrderDetailsScreen> createState() => _OrderDetailsScreenState();
}
class _OrderDetailsScreenState extends State<OrderDetailsScreen> {
  @override
  Widget build(BuildContext context) {
    final cubit = context.read<OrdersCubit>();
    return ElevatedButton(onPressed: () async {
      await Supabase.instance.client.functions.invoke('create-payment', body: {'id': widget.id});
    }, child: const Text('Pay "now" {x}'));
  }
}

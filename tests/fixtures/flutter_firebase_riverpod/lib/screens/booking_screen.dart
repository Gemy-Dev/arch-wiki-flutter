@RoutePage()
class BookingScreen extends HookConsumerWidget {
  const BookingScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(bookingNotifierProvider);
    return const SizedBox();
  }
}

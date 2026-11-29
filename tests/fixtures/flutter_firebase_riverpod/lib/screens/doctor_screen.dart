@RoutePage()
class DoctorScreen extends ConsumerStatefulWidget {
  const DoctorScreen({super.key, @PathParam('id') required this.id});
  final String id;
  @override
  ConsumerState<DoctorScreen> createState() => _DoctorScreenState();
}
class _DoctorScreenState extends ConsumerState<DoctorScreen> {
  @override
  Widget build(BuildContext context) {
    final b = ref.read(bookingNotifierProvider.notifier);
    return TextButton(onPressed: () => context.router.push(const BookingRoute()), child: const Text('Book'));
  }
}

@RoutePage()
class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final doctors = ref.watch(doctorsProvider);
    final user = ref.watch(authControllerProvider);
    return ListView(children: [ListTile(onTap: () => context.router.push(DoctorRoute(id: '1')))]);
  }
}

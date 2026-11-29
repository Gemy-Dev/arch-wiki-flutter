@AutoRouterConfig()
class AppRouter extends _$AppRouter {
  @override
  List<AutoRoute> get routes => [
    AutoRoute(page: HomeRoute.page, path: '/', initial: true),
    AutoRoute(page: DoctorRoute.page, path: '/doctor/:id'),
    AutoRoute(page: BookingRoute.page, path: '/booking'),
  ];
}

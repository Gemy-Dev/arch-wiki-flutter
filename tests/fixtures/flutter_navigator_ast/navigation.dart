class BuildContext {}
class Widget {}
class DownloadsPage extends Widget {
  const DownloadsPage();
}

class NavigatorState {
  Future<dynamic>? pushNamed(String routeName) => null;
}

class NavigatorKey {
  NavigatorState? get currentState => NavigatorState();
}

class AppNavigator {
  static Future<dynamic>? toDownloads() =>
      NavigatorKey().currentState?.pushNamed('/downloads');
}

extension NavigationExtensions on BuildContext {
  Future<T?> push<T>(Widget page) async => null;
}

void openDownloads(BuildContext context) {
  context.push(const DownloadsPage());
  AppNavigator.toDownloads();
}

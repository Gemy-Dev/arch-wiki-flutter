class MyRepository {}

class SampleCubit {}

class SampleBloc {}

class SampleScreen {}

class GetIt {
  static final GetIt instance = GetIt();
  void registerFactory<T>(T Function() factory) {}
}

class Provider<T> {
  Provider({required T Function(Object?) create});
}

class BlocProvider<T> {
  BlocProvider({required T Function(Object?) create});
}

class MultiProvider {
  MultiProvider({required List<Object> providers, required Object child});
}

class MultiBlocProvider {
  MultiBlocProvider({required List<Object> providers, required Object child});
}

final getIt = GetIt.instance;

void registerDependencies() {
  getIt.registerFactory<MyRepository>(() => MyRepository());
}

final providers = MultiProvider(
  providers: [
    Provider<MyRepository>(create: (_) => MyRepository()),
    BlocProvider<SampleCubit>(create: (_) => SampleCubit()),
  ],
  child: SampleScreen(),
);

final blocProviders = MultiBlocProvider(
  providers: [
    BlocProvider<SampleBloc>(create: (_) => SampleBloc()),
  ],
  child: SampleScreen(),
);

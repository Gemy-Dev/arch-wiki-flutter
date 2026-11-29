const _k = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIiwiaXNzIjoic3VwYWJhc2UifQ.c2lnbmF0dXJlc2lnbmF0dXJl';
class AuthBloc extends Bloc<AuthEvent, AuthState> {
  AuthBloc() : super(AuthInitial()) {
    on<LoginRequested>((e, emit) async { await Supabase.instance.client.auth.signInWithPassword(email: e.email, password: e.password); });
    on<LogoutRequested>((e, emit) async { await Supabase.instance.client.auth.signOut(); });
    final p = Supabase.instance.client.from('profiles').select();
  }
}
abstract class AuthEvent {}
class LoginRequested extends AuthEvent { final String email=''; final String password=''; }
class LogoutRequested extends AuthEvent {}
abstract class AuthState {}
class AuthInitial extends AuthState {}

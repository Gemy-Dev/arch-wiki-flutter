final firestoreProvider = Provider<FirebaseFirestore>((ref) => FirebaseFirestore.instance);
final doctorsRepositoryProvider = Provider((ref) => DoctorsRepository(ref.watch(firestoreProvider)));
final doctorsProvider = FutureProvider.autoDispose<List<Doctor>>((ref) async {
  return ref.watch(doctorsRepositoryProvider).getDoctors();
});
final authControllerProvider = StateNotifierProvider<AuthController, User?>((ref) => AuthController());
class AuthController extends StateNotifier<User?> {
  AuthController() : super(null);
  Future<void> login(String e, String p) async {
    await FirebaseAuth.instance.signInWithEmailAndPassword(email: e, password: p);
  }
}

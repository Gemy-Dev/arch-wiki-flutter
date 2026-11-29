@riverpod
class BookingNotifier extends _$BookingNotifier {
  @override
  FutureOr<List<Appointment>> build() => [];
  Future<void> book(String doctorId) async {
    final uid = FirebaseAuth.instance.currentUser!.uid;
    await FirebaseFirestore.instance.collection('users').doc(uid).collection('appointments').add({'doctor': doctorId});
    await FirebaseFunctions.instance.httpsCallable('bookSlot').call({'d': doctorId});
    await FirebaseFirestore.instance.collection('payments').add({'x': 1});
  }
}
@riverpod
Future<List<String>> specialties(SpecialtiesRef ref) async => [];

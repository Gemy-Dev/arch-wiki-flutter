class DoctorsRepository {
  final FirebaseFirestore _db;
  DoctorsRepository(this._db);
  Future<List<Doctor>> getDoctors() async {
    final snap = await _db.collection('doctors').where('active', isEqualTo: true).orderBy('name').get();
    return snap.docs.map((d) => Doctor.fromJson(d.data())).toList();
  }
  Stream<Doctor> watchDoctor(String id) => _db.collection('doctors').doc(id).snapshots().map((s) => Doctor.fromJson(s.data()!));
}

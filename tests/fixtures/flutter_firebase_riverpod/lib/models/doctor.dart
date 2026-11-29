class Doctor { final String name; Doctor(this.name); factory Doctor.fromJson(Map<String,dynamic> j) => Doctor(j['name']); }
class Appointment {}

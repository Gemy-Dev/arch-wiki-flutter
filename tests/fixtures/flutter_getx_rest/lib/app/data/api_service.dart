class ApiService {
  final Dio _dio = Dio(BaseOptions(baseUrl: 'https://shop.example.com/api'));
  Future<List<String>> cart() async { final r = await _dio.get('/cart'); await _dio.post<Map<String,dynamic>>('/cart/checkout', data: {}); return []; }
}

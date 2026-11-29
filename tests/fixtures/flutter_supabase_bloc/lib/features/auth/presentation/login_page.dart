import 'package:flutter/material.dart';
class LoginPage extends StatelessWidget {
  const LoginPage({super.key});
  @override
  Widget build(BuildContext context) => BlocBuilder<AuthBloc, AuthState>(builder: (c, s) => TextButton(onPressed: () => context.go('/'), child: const Text('x')));
}

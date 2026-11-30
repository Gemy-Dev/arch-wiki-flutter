import 'dart:convert';
import 'dart:io';

import 'package:analyzer/dart/analysis/utilities.dart';
import 'package:analyzer/dart/ast/ast.dart';
import 'package:analyzer/dart/ast/visitor.dart';

String _typeName(AstNode? node) => node?.toSource() ?? '';

String _annotationName(Annotation annotation) => annotation.name.toSource();

class _ConstructorCollector extends RecursiveAstVisitor<void> {
  final List<Map<String, Object?>> constructors = [];

  @override
  void visitInstanceCreationExpression(InstanceCreationExpression node) {
    constructors.add({
      'name': node.constructorName.type.toSource(),
      'offset': node.offset,
    });
    super.visitInstanceCreationExpression(node);
  }

  @override
  void visitMethodInvocation(MethodInvocation node) {
    final name = node.methodName.name;
    if (name.isNotEmpty && name[0].toUpperCase() == name[0]) {
      constructors.add({'name': name, 'offset': node.offset});
    }
    super.visitMethodInvocation(node);
  }

  @override
  void visitFunctionExpression(FunctionExpression node) {
    // Ensure route-builder callbacks are walked even when the enclosing
    // expression visitor does not descend into a closure body.
    node.body.accept(this);
  }

  @override
  void visitFunctionExpressionInvocation(FunctionExpressionInvocation node) {
    // With parse-only analysis, Dart may represent an unprefixed generic
    // constructor-like call (e.g. PageRouteBuilder<T>(...)) as a function
    // invocation. Preserve it for resolution against declared project classes.
    constructors.add({
      'name': node.function.toSource(),
      'offset': node.offset,
    });
    super.visitFunctionExpressionInvocation(node);
  }
}

class _Collector extends RecursiveAstVisitor<void> {
  final String source;
  final List<Map<String, Object?>> classes = [];
  final List<Map<String, Object?>> enums = [];
  final List<String> imports = [];
  final List<Map<String, Object?>> networkImports = [];
  final List<Map<String, Object?>> networkClients = [];
  final List<Map<String, Object?>> backendClients = [];
  final List<Map<String, Object?>> variables = [];
  final List<Map<String, Object?>> navigation = [];
  final List<Map<String, Object?>> invocations = [];
  final List<Map<String, Object?>> creations = [];
  final List<Map<String, Object?>> diagnostics = [];

  _Collector(this.source);

  String _executableContext(AstNode node) {
    AstNode? current = node.parent;
    while (current != null) {
      if (current is MethodDeclaration) {
        return 'method:${current.name.lexeme}@${current.offset}';
      }
      if (current is FunctionDeclaration) {
        return 'function:${current.name.lexeme}@${current.offset}';
      }
      if (current is FunctionExpression) {
        return 'closure@${current.offset}';
      }
      current = current.parent;
    }
    return '<top-level>';
  }

  String _classContext(AstNode node) {
    AstNode? current = node.parent;
    while (current != null) {
      if (current is ClassDeclaration) return current.name.lexeme;
      current = current.parent;
    }
    return '';
  }

  int _line(int offset) {
    var line = 1;
    for (var i = 0; i < offset && i < source.length; i++) {
      if (source.codeUnitAt(i) == 10) line++;
    }
    return line;
  }


  void _recordCreation(
    String name,
    ArgumentList argumentList,
    AstNode node, {
    List<String> typeArguments = const [],
  }) {
    final namedConstructorTargets = <String, List<Map<String, Object?>>>{};
    for (final argument in argumentList.arguments) {
      if (argument is NamedExpression) {
        final collector = _ConstructorCollector();
        argument.expression.accept(collector);
        namedConstructorTargets[argument.name.label.name] = collector.constructors;
      }
    }
    creations.add({
      'name': name,
      'typeArguments': typeArguments,
      'arguments': argumentList.arguments.map((e) => e.toSource()).toList(),
      'namedArguments': {
        for (final argument in argumentList.arguments)
          if (argument is NamedExpression)
            argument.name.label.name: argument.expression.toSource(),
      },
      'namedConstructorTargets': namedConstructorTargets,
      'offset': node.offset,
      'line': _line(node.offset),
      'source': node.toSource(),
    });
  }

  @override
  void visitClassDeclaration(ClassDeclaration node) {
    classes.add({
      'name': node.name.lexeme,
      'abstract': node.abstractKeyword != null,
      'extends': _typeName(node.extendsClause?.superclass),
      'with': node.withClause?.mixinTypes.map((e) => e.toSource()).join(', ') ?? '',
      'implements': node.implementsClause?.interfaces.map((e) => e.toSource()).join(', ') ?? '',
      'annotations': node.metadata.map(_annotationName).toList(),
      'start': node.offset,
      'bodyStart': node.leftBracket.offset,
      'end': node.rightBracket.end - 1,
      'line': _line(node.offset),
    });
    super.visitClassDeclaration(node);
  }

  @override
  void visitEnumDeclaration(EnumDeclaration node) {
    enums.add({
      'name': node.name.lexeme,
      'values': node.constants.map((e) => e.name.lexeme).toList(),
      'start': node.offset,
      'end': node.rightBracket.end - 1,
      'line': _line(node.offset),
    });
    super.visitEnumDeclaration(node);
  }

  @override
  void visitImportDirective(ImportDirective node) {
    final uri = node.uri.stringValue ?? node.uri.toSource().replaceAll("'", '');
    imports.add(uri);
    if (uri.startsWith('package:dio/') || uri.startsWith('package:http/')) {
      networkImports.add({'uri': uri, 'prefix': node.prefix?.name ?? ''});
    }
    super.visitImportDirective(node);
  }

  @override
  void visitVariableDeclarationList(VariableDeclarationList node) {
    final declaredType = node.type?.toSource() ?? '';
    for (final variable in node.variables) {
      final initializer = variable.initializer?.toSource() ?? '';
      variables.add({
        'name': variable.name.lexeme,
        'type': declaredType,
        'initializer': initializer,
        'className': _classContext(variable),
        'context': _executableContext(variable),
        'offset': variable.offset,
      });
      final isDio = declaredType == 'Dio' ||
          RegExp(r'^(?:const\s+)?Dio\s*\(').hasMatch(initializer);
      final isHttpClient = declaredType.endsWith('.Client') ||
          declaredType == 'Client';
      const backendTypes = {
        'FirebaseFirestore', 'FirebaseAuth', 'FirebaseStorage',
        'FirebaseDatabase', 'FirebaseFunctions', 'SupabaseClient',
      };
      final backendType = backendTypes.contains(declaredType) ||
          backendTypes.any((type) => initializer.startsWith('$type(') ||
              initializer.startsWith('$type.instance'));
      if (backendType) {
        backendClients.add({
          'name': variable.name.lexeme,
          'type': declaredType,
          'initializer': initializer,
        });
      }
      if (isDio || isHttpClient) {
        networkClients.add({
          'name': variable.name.lexeme,
          'type': declaredType,
          'initializer': initializer,
        });
      }
    }
    super.visitVariableDeclarationList(node);
  }

  @override
  void visitInstanceCreationExpression(InstanceCreationExpression node) {
    _recordCreation(
      node.constructorName.type.toSource(),
      node.argumentList,
      node,
      typeArguments: node.constructorName.type.typeArguments?.arguments
              .map((e) => e.toSource()).toList() ??
          [],
    );
    super.visitInstanceCreationExpression(node);
  }

  @override
  void visitFunctionExpressionInvocation(FunctionExpressionInvocation node) {
    final functionName = node.function.toSource();
    if (functionName.isNotEmpty && functionName[0].toUpperCase() == functionName[0]) {
      _recordCreation(
        functionName,
        node.argumentList,
        node,
        typeArguments: node.typeArguments?.arguments
                .map((e) => e.toSource()).toList() ??
            [],
      );
    }
    super.visitFunctionExpressionInvocation(node);
  }

  @override
  void visitMethodInvocation(MethodInvocation node) {
    final method = node.methodName.name;
    final args = node.argumentList.arguments;
    if (method.isNotEmpty && method[0].toUpperCase() == method[0]) {
      _recordCreation(method, node.argumentList, node);
    }
    final named = <String, String>{};
    for (final arg in args) {
      if (arg is NamedExpression) {
        named[arg.name.label.name] = arg.expression.toSource();
      }
    }
    final constructorCollector = _ConstructorCollector();
    final namedConstructorTargets = <String, List<Map<String, Object?>>>{};
    for (final arg in args) {
      arg.accept(constructorCollector);
      if (arg is NamedExpression) {
        final collector = _ConstructorCollector();
        arg.expression.accept(collector);
        namedConstructorTargets[arg.name.label.name] = collector.constructors;
      }
    }
    final invocation = <String, Object?>{
      'method': method,
      'target': node.target?.toSource() ?? '',
      'typeArguments': node.typeArguments?.arguments.map((e) => e.toSource()).toList() ?? [],
      'arguments': args.map((e) => e.toSource()).toList(),
      'namedArguments': named,
      'destinationConstructors': constructorCollector.constructors,
      'namedConstructorTargets': namedConstructorTargets,
      'offset': node.offset,
      'line': _line(node.offset),
      'context': _executableContext(node),
      'source': node.toSource(),
    };
    invocations.add(invocation);

    const navigationMethods = {
      'push', 'pushReplacement', 'pushAndRemoveUntil', 'pushNamed',
      'pushReplacementNamed', 'pushNamedAndRemoveUntil', 'popAndPushNamed',
      'go', 'goNamed', 'replace', 'replaceNamed', 'navigate',
      'to', 'off', 'offAll', 'toNamed', 'offNamed', 'offAllNamed',
    };
    if (navigationMethods.contains(method)) {
      navigation.add(invocation);
    }
    super.visitMethodInvocation(node);
  }
}

Future<void> main(List<String> args) async {
  final filePaths = args.length == 1 && args.single == '--stdin'
      ? await stdin.transform(utf8.decoder).transform(const LineSplitter()).toList()
      : args;
  if (filePaths.isEmpty) {
    stderr.writeln('Usage: dart run bin/dart_ast_analyzer.dart <file.dart> [...]');
    stderr.writeln('       dart run bin/dart_ast_analyzer.dart --stdin < file-list.txt');
    exitCode = 64;
    return;
  }

  final output = <String, Object?>{};
  for (final filePath in filePaths) {
    final file = File(filePath);
    try {
      final source = await file.readAsString();
      final parsed = parseString(content: source, path: filePath, throwIfDiagnostics: false);
      final collector = _Collector(source);
      parsed.unit.accept(collector);
      output[filePath] = {
        'classes': collector.classes,
        'enums': collector.enums,
        'imports': collector.imports,
        'networkImports': collector.networkImports,
        'networkClients': collector.networkClients,
        'backendClients': collector.backendClients,
        'variables': collector.variables,
        'navigation': collector.navigation,
        'invocations': collector.invocations,
        'creations': collector.creations,
        'parseErrors': parsed.errors.map((e) => {
          'message': e.message,
          'line': e.offset < 0 ? 0 : source.substring(0, e.offset.clamp(0, source.length)).split('\n').length,
        }).toList(),
      };
    } catch (error) {
      output[filePath] = {'error': error.toString()};
    }
  }
  stdout.writeln(jsonEncode(output));
}

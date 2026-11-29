import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:jad_bot/main.dart';

void main() {
  testWidgets('JadBotApp smoke test', (WidgetTester tester) async {
    await tester.pumpWidget(
      const ProviderScope(
        child: JadBotApp(),
      ),
    );

    // Verify app title and voice wake system card
    expect(find.text('JAD BOT'), findsOneWidget);
    expect(find.text('VOICE WAKE SYSTEM'), findsOneWidget);
    expect(find.text('"Hello, Jad"'), findsOneWidget);
    expect(find.text('"Hi, Jad"'), findsOneWidget);
    expect(find.text('"Wakeup, Jad"'), findsOneWidget);
    expect(find.text('"Hey, Jad"'), findsOneWidget);
    expect(find.text('"Jad"'), findsOneWidget);
  });
}

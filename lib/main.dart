import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'models/bot_models.dart';
import 'providers/bot_provider.dart';
import 'widgets/ai_core_widget.dart';
import 'widgets/alarm_section_card.dart';
import 'widgets/chat_feed_widget.dart';
import 'widgets/standby_wake_card.dart';
import 'widgets/weather_news_card.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  SystemChrome.setSystemUIOverlayStyle(
    const SystemUiOverlayStyle(
      statusBarColor: Colors.transparent,
      statusBarIconBrightness: Brightness.light,
    ),
  );
  runApp(
    const ProviderScope(
      child: JadBotApp(),
    ),
  );
}

class JadBotApp extends StatelessWidget {
  const JadBotApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Jad Bot',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        brightness: Brightness.dark,
        scaffoldBackgroundColor: const Color(0xFF0B0F19),
        colorScheme: const ColorScheme.dark(
          primary: Color(0xFF00F0FF),
          secondary: Color(0xFF8B5CF6),
          surface: Color(0xFF151D2A),
        ),
        appBarTheme: const AppBarTheme(
          backgroundColor: Color(0xFF0B0F19),
          elevation: 0,
        ),
      ),
      home: const JadBotHomeScreen(),
    );
  }
}

class JadBotHomeScreen extends ConsumerWidget {
  const JadBotHomeScreen({super.key});

  void _showServerSettings(BuildContext context, WidgetRef ref) {
    final state = ref.read(botStateProvider);
    final controller = TextEditingController(text: state.serverUrl);

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: const Color(0xFF151D2A),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (ctx) {
        return Padding(
          padding: EdgeInsets.only(
            left: 20,
            right: 20,
            top: 24,
            bottom: MediaQuery.of(ctx).viewInsets.bottom + 24,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Row(
                children: [
                  Icon(Icons.settings_ethernet, color: Color(0xFF00F0FF)),
                  SizedBox(width: 8),
                  Text(
                    'Backend Server Configuration',
                    style: TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              const Text(
                'Configure the endpoint for Android Emulator (10.0.2.2:8000), iOS Simulator (localhost:8000), or your local Wi-Fi IP.',
                style: TextStyle(color: Color(0xFF94A3B8), fontSize: 12),
              ),
              const SizedBox(height: 16),
              TextField(
                controller: controller,
                style: const TextStyle(color: Colors.white, fontSize: 14),
                decoration: InputDecoration(
                  filled: true,
                  fillColor: const Color(0xFF0F172A),
                  border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                  labelText: 'Server URL',
                  labelStyle: const TextStyle(color: Color(0xFF38BDF8)),
                ),
              ),
              const SizedBox(height: 16),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => Navigator.pop(ctx),
                      child: const Text('Cancel'),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: ElevatedButton(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFF0284C7),
                        foregroundColor: Colors.white,
                      ),
                      onPressed: () {
                        ref.read(botStateProvider.notifier).setServerUrl(controller.text);
                        Navigator.pop(ctx);
                      },
                      child: const Text('Save & Connect'),
                    ),
                  ),
                ],
              ),
            ],
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final botState = ref.watch(botStateProvider);
    final notifier = ref.read(botStateProvider.notifier);

    return Scaffold(
      appBar: AppBar(
        title: Row(
          children: [
            Container(
              padding: const EdgeInsets.all(6),
              decoration: BoxDecoration(
                color: const Color(0xFF00F0FF).withValues(alpha: 0.15),
                borderRadius: BorderRadius.circular(8),
              ),
              child: const Icon(Icons.auto_awesome, color: Color(0xFF00F0FF), size: 18),
            ),
            const SizedBox(width: 10),
            const Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'JAD BOT',
                  style: TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w800,
                    letterSpacing: 1.2,
                    color: Colors.white,
                  ),
                ),
                Text(
                  'AI Morning & Voice Assistant (Mobile)',
                  style: TextStyle(fontSize: 10, color: Color(0xFF64748B)),
                ),
              ],
            ),
          ],
        ),
        actions: [
          // Connection Pill
          Container(
            margin: const EdgeInsets.symmetric(vertical: 12),
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
            decoration: BoxDecoration(
              color: botState.isConnected
                  ? const Color(0xFF10B981).withValues(alpha: 0.15)
                  : Colors.amber.withValues(alpha: 0.15),
              borderRadius: BorderRadius.circular(20),
              border: Border.all(
                color: botState.isConnected ? const Color(0xFF10B981) : Colors.amber,
                width: 1,
              ),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Container(
                  width: 6,
                  height: 6,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: botState.isConnected ? const Color(0xFF10B981) : Colors.amber,
                  ),
                ),
                const SizedBox(width: 6),
                Text(
                  botState.isConnected ? 'Online' : 'Local Mode',
                  style: TextStyle(
                    color: botState.isConnected ? const Color(0xFF10B981) : Colors.amber,
                    fontSize: 10,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
          ),
          IconButton(
            icon: const Icon(Icons.settings, color: Color(0xFF94A3B8), size: 20),
            onPressed: () => _showServerSettings(context, ref),
          ),
          const SizedBox(width: 8),
        ],
      ),
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, constraints) {
            final isWide = constraints.maxWidth > 900;

            if (isWide) {

              // Two column tablet/landscape view
              return Row(
                children: [
                  Expanded(
                    flex: 1,
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        children: [
                          AICoreWidget(
                            mode: botState.mode,
                            activity: botState.activity,
                            onTap: () {
                              if (botState.mode == BotMode.standby) {
                                notifier.wakeUp('Tapped AI Core');
                              } else {
                                notifier.goToSleep('Tapped AI Core');
                              }
                            },
                          ),
                          const SizedBox(height: 20),
                          const StandbyWakeCard(),
                          const SizedBox(height: 16),
                          const AlarmSectionCard(),
                          const SizedBox(height: 16),
                          const WeatherNewsCard(),
                        ],
                      ),
                    ),
                  ),
                  const VerticalDivider(width: 1, color: Color(0xFF1E293B)),
                  const Expanded(
                    flex: 1,
                    child: Padding(
                      padding: EdgeInsets.all(16),
                      child: ChatFeedWidget(),
                    ),
                  ),
                ],
              );
            }

            // Single column portrait mobile layout
            return DefaultTabController(
              length: 2,
              child: Column(
                children: [
                  const TabBar(
                    indicatorColor: Color(0xFF00F0FF),
                    labelColor: Color(0xFF00F0FF),
                    unselectedLabelColor: Color(0xFF64748B),
                    tabs: [
                      Tab(icon: Icon(Icons.dashboard_outlined), text: 'Core & Controls'),
                      Tab(icon: Icon(Icons.chat_bubble_outline), text: 'Transcript & Chat'),
                    ],
                  ),
                  Expanded(
                    child: TabBarView(
                      children: [
                        // Tab 1: Core Dashboard
                        SingleChildScrollView(
                          padding: const EdgeInsets.all(16),
                          child: Column(
                            children: [
                              const SizedBox(height: 10),
                              AICoreWidget(
                                mode: botState.mode,
                                activity: botState.activity,
                                onTap: () {
                                  if (botState.mode == BotMode.standby) {
                                    notifier.wakeUp('Tapped AI Core');
                                  } else {
                                    notifier.goToSleep('Tapped AI Core');
                                  }
                                },
                              ),
                              const SizedBox(height: 20),

                              // Last Message Speech Bubble
                              Container(
                                width: double.infinity,
                                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                                decoration: BoxDecoration(
                                  color: const Color(0xFF151D2A),
                                  borderRadius: BorderRadius.circular(16),
                                  border: Border.all(color: const Color(0xFF334155)),
                                ),
                                child: Row(
                                  children: [
                                    const Icon(Icons.format_quote, color: Color(0xFF38BDF8), size: 18),
                                    const SizedBox(width: 10),
                                    Expanded(
                                      child: Text(
                                        botState.lastMessage,
                                        style: const TextStyle(
                                          color: Color(0xFFE2E8F0),
                                          fontSize: 12,
                                          fontStyle: FontStyle.italic,
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                              ),

                              const SizedBox(height: 16),
                              const StandbyWakeCard(),
                              const SizedBox(height: 16),
                              const AlarmSectionCard(),
                              const SizedBox(height: 16),
                              const WeatherNewsCard(),
                              const SizedBox(height: 24),
                            ],
                          ),
                        ),

                        // Tab 2: Chat & Live Transcript
                        const Padding(
                          padding: EdgeInsets.all(16),
                          child: ChatFeedWidget(),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            );
          },
        ),
      ),
    );
  }
}

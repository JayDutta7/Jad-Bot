import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../providers/bot_provider.dart';

class WeatherNewsCard extends ConsumerWidget {
  const WeatherNewsCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final botState = ref.watch(botStateProvider);
    final notifier = ref.read(botStateProvider.notifier);

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF151D2A),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0xFF334155)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Row(
                children: [
                  const Icon(Icons.wb_sunny_outlined, color: Colors.amber, size: 20),
                  const SizedBox(width: 8),
                  Text(
                    botState.weather.location,
                    style: const TextStyle(
                      color: Color(0xFFE2E8F0),
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ],
              ),
              Text(
                botState.weather.temperature,
                style: const TextStyle(
                  color: Colors.white,
                  fontSize: 18,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            botState.weather.condition,
            style: const TextStyle(color: Color(0xFF94A3B8), fontSize: 12),
          ),
          const SizedBox(height: 14),
          const Text(
            'QUICK VOICE ACTIONS',
            style: TextStyle(
              color: Color(0xFF64748B),
              fontSize: 10,
              fontWeight: FontWeight.w700,
              letterSpacing: 1.1,
            ),
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              ActionChip(
                avatar: const Icon(Icons.newspaper, size: 14, color: Color(0xFF38BDF8)),
                label: const Text('Morning News', style: TextStyle(fontSize: 11)),
                backgroundColor: const Color(0xFF0F172A),
                side: const BorderSide(color: Color(0xFF334155)),
                onPressed: () => notifier.sendUserMessage('What are today\'s latest news headlines?'),
              ),
              ActionChip(
                avatar: const Icon(Icons.cloud, size: 14, color: Color(0xFF38BDF8)),
                label: const Text('Weather Forecast', style: TextStyle(fontSize: 11)),
                backgroundColor: const Color(0xFF0F172A),
                side: const BorderSide(color: Color(0xFF334155)),
                onPressed: () => notifier.sendUserMessage('Tell me today\'s weather forecast'),
              ),
              ActionChip(
                avatar: const Icon(Icons.check_circle_outline, size: 14, color: Color(0xFF38BDF8)),
                label: const Text('Check Tasks', style: TextStyle(fontSize: 11)),
                backgroundColor: const Color(0xFF0F172A),
                side: const BorderSide(color: Color(0xFF334155)),
                onPressed: () => notifier.sendUserMessage('Do I have any pending reminders?'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

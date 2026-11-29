import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../models/bot_models.dart';
import '../providers/bot_provider.dart';

class StandbyWakeCard extends ConsumerWidget {
  const StandbyWakeCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final botState = ref.watch(botStateProvider);
    final notifier = ref.read(botStateProvider.notifier);
    final isStandby = botState.mode == BotMode.standby;

    final wakeCommands = [
      'Hello, Jad',
      'Hi, Jad',
      'Wakeup, Jad',
      'Hey, Jad',
      'Jad',
    ];

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF151D2A),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(
          color: isStandby
              ? const Color(0xFF6366F1).withValues(alpha: 0.3)
              : const Color(0xFF00F0FF).withValues(alpha: 0.3),
          width: 1.5,
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.25),
            blurRadius: 12,
            offset: const Offset(0, 4),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Row(
                children: [
                  Icon(
                    isStandby ? Icons.record_voice_over : Icons.bolt,
                    color: isStandby ? const Color(0xFF818CF8) : const Color(0xFF00F0FF),
                    size: 22,
                  ),
                  const SizedBox(width: 8),
                  Text(
                    isStandby ? 'VOICE WAKE SYSTEM' : 'ACTIVE ASSISTANT MODE',
                    style: TextStyle(
                      color: isStandby ? const Color(0xFFC7D2FE) : const Color(0xFF67E8F9),
                      fontSize: 13,
                      fontWeight: FontWeight.w700,
                      letterSpacing: 1.1,
                    ),
                  ),
                ],
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  color: isStandby
                      ? Colors.amber.withValues(alpha: 0.15)
                      : const Color(0xFF10B981).withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(
                    color: isStandby ? Colors.amber : const Color(0xFF10B981),
                    width: 1,
                  ),
                ),
                child: Text(
                  isStandby ? 'Command Only' : 'Active 60s',
                  style: TextStyle(
                    color: isStandby ? Colors.amber : const Color(0xFF10B981),
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),

          if (isStandby) ...[
            const Text(
              'The system wakes up ONLY on voice commands. Say or tap any of the commands below:',
              style: TextStyle(
                color: Color(0xFF94A3B8),
                fontSize: 12,
                height: 1.4,
              ),
            ),
            const SizedBox(height: 14),

            // Command Chips
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: wakeCommands.map((cmd) {
                return InkWell(
                  onTap: () => notifier.checkVoiceWakePhrase(cmd),
                  borderRadius: BorderRadius.circular(12),
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                    decoration: BoxDecoration(
                      color: const Color(0xFF0F172A),
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: const Color(0xFF38BDF8).withValues(alpha: 0.4)),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.mic, size: 14, color: Color(0xFF38BDF8)),
                        const SizedBox(width: 6),
                        Text(
                          '"$cmd"',
                          style: const TextStyle(
                            color: Colors.white,
                            fontSize: 12,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
                  ),
                );
              }).toList(),
            ),

            const SizedBox(height: 14),
            Container(
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: const Color(0xFF0F172A),
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: const Color(0xFF1E293B)),
              ),
              child: const Row(
                children: [
                  Icon(Icons.info_outline, color: Color(0xFF64748B), size: 16),
                  SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Microphone listens continuously with minimal CPU. Ignores ambient noise and non-wake speech.',
                      style: TextStyle(color: Color(0xFF64748B), fontSize: 11),
                    ),
                  ),
                ],
              ),
            ),
          ] else ...[
            // ACTIVE MODE Controls
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: const Color(0xFF0F172A),
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: const Color(0xFF00F0FF).withValues(alpha: 0.3)),
              ),
              child: Column(
                children: [
                  const Row(
                    children: [
                      Icon(Icons.check_circle_outline, color: Color(0xFF10B981), size: 20),
                      SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          'JAD is awake and listening. Say "Jad, go to sleep" or wait 60s idle to return to standby.',
                          style: TextStyle(color: Color(0xFFE2E8F0), fontSize: 12),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton.icon(
                          onPressed: () => notifier.goToSleep(),
                          style: OutlinedButton.styleFrom(
                            side: const BorderSide(color: Color(0xFF64748B)),
                            foregroundColor: const Color(0xFF94A3B8),
                            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                            padding: const EdgeInsets.symmetric(vertical: 10),
                          ),
                          icon: const Icon(Icons.bedtime, size: 16),
                          label: const Text('Go to Sleep', style: TextStyle(fontSize: 12)),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: ElevatedButton.icon(
                          onPressed: () => notifier.triggerAlarm(),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: const Color(0xFFEF4444),
                            foregroundColor: Colors.white,
                            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                            padding: const EdgeInsets.symmetric(vertical: 10),
                          ),
                          icon: const Icon(Icons.alarm, size: 16),
                          label: const Text('Test Alarm', style: TextStyle(fontSize: 12)),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

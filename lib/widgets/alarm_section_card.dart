import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../models/bot_models.dart';
import '../providers/bot_provider.dart';

class AlarmSectionCard extends ConsumerWidget {
  const AlarmSectionCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final botState = ref.watch(botStateProvider);
    final notifier = ref.read(botStateProvider.notifier);

    final hourStr = botState.alarmHour.toString().padLeft(2, '0');
    final minStr = botState.alarmMinute.toString().padLeft(2, '0');
    final period = botState.alarmHour < 12 ? 'AM' : 'PM';
    final isAlarmRinging = botState.mode == BotMode.alarm;

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF151D2A),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(
          color: isAlarmRinging
              ? const Color(0xFFEF4444)
              : const Color(0xFF334155),
          width: isAlarmRinging ? 2.0 : 1.0,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Expanded(
                child: Row(
                  children: [
                    Icon(Icons.alarm, color: Color(0xFFF59E0B), size: 18),
                    SizedBox(width: 8),
                    Flexible(
                      child: Text(
                        'DAILY ALARM',
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          color: Color(0xFFE2E8F0),
                          fontSize: 13,
                          fontWeight: FontWeight.w700,
                          letterSpacing: 1.1,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              if (isAlarmRinging)
                ElevatedButton(
                  onPressed: () => notifier.dismissAlarm(),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: const Color(0xFFEF4444),
                    foregroundColor: Colors.white,
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
                  ),
                  child: const Text('DISMISS', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 11)),
                )
              else
                IconButton(
                  icon: const Icon(Icons.edit_calendar, color: Color(0xFF94A3B8), size: 18),
                  tooltip: 'Change Alarm Time',
                  onPressed: () async {
                    final time = await showTimePicker(
                      context: context,
                      initialTime: TimeOfDay(hour: botState.alarmHour, minute: botState.alarmMinute),
                    );
                    if (time != null) {
                      notifier.setAlarmTime(time.hour, time.minute);
                    }
                  },
                ),
            ],
          ),
          const SizedBox(height: 10),
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 8,
            runSpacing: 6,
            children: [
              Row(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.baseline,
                textBaseline: TextBaseline.alphabetic,
                children: [
                  Text(
                    '$hourStr:$minStr',
                    style: TextStyle(
                      fontSize: 30,
                      fontWeight: FontWeight.bold,
                      color: isAlarmRinging ? const Color(0xFFEF4444) : Colors.white,
                      letterSpacing: 1.5,
                    ),
                  ),
                  const SizedBox(width: 6),
                  Text(
                    '$period IST',
                    style: const TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                      color: Color(0xFF94A3B8),
                    ),
                  ),
                ],
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  color: const Color(0xFF0F172A),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: const Color(0xFF334155)),
                ),
                child: const Text(
                  'Mon - Sun Active',
                  style: TextStyle(color: Color(0xFF38BDF8), fontSize: 11, fontWeight: FontWeight.w600),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          const Text(
            'Overnight sleep-lock active. Triggers morning routine with English news briefing & weather report.',
            style: TextStyle(color: Color(0xFF64748B), fontSize: 11),
          ),
        ],
      ),
    );
  }
}

import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../models/bot_models.dart';

class AICoreWidget extends StatefulWidget {
  final BotMode mode;
  final AgentActivity activity;
  final VoidCallback onTap;

  const AICoreWidget({
    super.key,
    required this.mode,
    required this.activity,
    required this.onTap,
  });

  @override
  State<AICoreWidget> createState() => _AICoreWidgetState();
}

class _AICoreWidgetState extends State<AICoreWidget> with SingleTickerProviderStateMixin {
  late AnimationController _controller;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 3),
    )..repeat();
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    Color primaryColor;
    Color secondaryColor;
    String statusText;
    IconData icon;

    switch (widget.mode) {
      case BotMode.standby:
        primaryColor = const Color(0xFF6366F1); // Indigo
        secondaryColor = const Color(0xFF8B5CF6); // Purple
        statusText = 'STANDBY';
        icon = Icons.bedtime_outlined;
        break;
      case BotMode.active:
        if (widget.activity == AgentActivity.listening) {
          primaryColor = const Color(0xFF06B6D4); // Cyan
          secondaryColor = const Color(0xFF10B981); // Emerald
          statusText = 'LISTENING';
          icon = Icons.mic;
        } else if (widget.activity == AgentActivity.thinking) {
          primaryColor = const Color(0xFFF59E0B); // Amber
          secondaryColor = const Color(0xFFEC4899); // Pink
          statusText = 'THINKING';
          icon = Icons.psychology;
        } else if (widget.activity == AgentActivity.speaking) {
          primaryColor = const Color(0xFF10B981); // Emerald
          secondaryColor = const Color(0xFF3B82F6); // Blue
          statusText = 'SPEAKING';
          icon = Icons.graphic_eq;
        } else {
          primaryColor = const Color(0xFF00F0FF); // Cyber Cyan
          secondaryColor = const Color(0xFF6366F1); // Indigo
          statusText = 'ACTIVE';
          icon = Icons.bolt;
        }
        break;
      case BotMode.alarm:
        primaryColor = const Color(0xFFEF4444); // Red
        secondaryColor = const Color(0xFFF97316); // Orange
        statusText = 'ALARM RINGING';
        icon = Icons.alarm_on;
        break;
    }

    return GestureDetector(
      onTap: widget.onTap,
      child: AnimatedBuilder(
        animation: _controller,
        builder: (context, child) {
          final pulse = math.sin(_controller.value * 2 * math.pi) * 0.08 + 1.0;
          return Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Stack(
                alignment: Alignment.center,
                children: [
                  // Outer Glow Aura
                  Container(
                    width: 170 * pulse,
                    height: 170 * pulse,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      gradient: RadialGradient(
                        colors: [
                          primaryColor.withValues(alpha: 0.35),
                          secondaryColor.withValues(alpha: 0.0),
                        ],
                      ),
                    ),
                  ),

                  // Rotating Energy Ring
                  Transform.rotate(
                    angle: _controller.value * 2 * math.pi,
                    child: Container(
                      width: 135,
                      height: 135,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        border: Border.all(
                          color: primaryColor.withValues(alpha: 0.6),
                          width: 2.5,
                        ),
                      ),
                    ),
                  ),

                  // Reverse Orbiting Ring
                  Transform.rotate(
                    angle: -_controller.value * 2 * math.pi,
                    child: Container(
                      width: 115,
                      height: 115,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        border: Border.all(
                          color: secondaryColor.withValues(alpha: 0.4),
                          width: 1.5,
                          style: BorderStyle.solid,
                        ),
                      ),
                    ),
                  ),

                  // Core Spherical Orb
                  Container(
                    width: 90,
                    height: 90,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      gradient: LinearGradient(
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                        colors: [
                          primaryColor,
                          secondaryColor,
                        ],
                      ),
                      boxShadow: [
                        BoxShadow(
                          color: primaryColor.withValues(alpha: 0.6),
                          blurRadius: 20,
                          spreadRadius: 2,
                        ),
                      ],
                    ),
                    child: Center(
                      child: Icon(
                        icon,
                        color: Colors.white,
                        size: 42,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 14),
              // State Pill Badge
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
                decoration: BoxDecoration(
                  color: primaryColor.withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(
                    color: primaryColor.withValues(alpha: 0.4),
                    width: 1.2,
                  ),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Container(
                      width: 8,
                      height: 8,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: primaryColor,
                        boxShadow: [
                          BoxShadow(
                            color: primaryColor.withValues(alpha: 0.8),
                            blurRadius: 6,
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 8),
                    Text(
                      statusText,
                      style: TextStyle(
                        color: primaryColor,
                        fontWeight: FontWeight.w700,
                        letterSpacing: 1.2,
                        fontSize: 12,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

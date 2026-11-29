import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../models/bot_models.dart';
import '../providers/bot_provider.dart';

class ChatFeedWidget extends ConsumerStatefulWidget {
  const ChatFeedWidget({super.key});

  @override
  ConsumerState<ChatFeedWidget> createState() => _ChatFeedWidgetState();
}

class _ChatFeedWidgetState extends ConsumerState<ChatFeedWidget> {
  final TextEditingController _textController = TextEditingController();
  final ScrollController _scrollController = ScrollController();

  @override
  void dispose() {
    _textController.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final botState = ref.watch(botStateProvider);
    final notifier = ref.read(botStateProvider.notifier);
    _scrollToBottom();

    return Container(
      decoration: BoxDecoration(
        color: const Color(0xFF151D2A),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0xFF334155)),
      ),
      child: Column(
        children: [
          // Header
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                const Expanded(
                  child: Row(
                    children: [
                      Icon(Icons.chat_bubble_outline, color: Color(0xFF38BDF8), size: 18),
                      SizedBox(width: 8),
                      Flexible(
                        child: Text(
                          'INTERACTION TRANSCRIPT',
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            color: Color(0xFFE2E8F0),
                            fontSize: 12,
                            fontWeight: FontWeight.w700,
                            letterSpacing: 1.1,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                Text(
                  '${botState.transcript.length} items',
                  style: const TextStyle(color: Color(0xFF64748B), fontSize: 11),
                ),
              ],
            ),
          ),
          const Divider(height: 1, color: Color(0xFF1E293B)),

          // Messages List
          Expanded(
            child: ListView.builder(
              controller: _scrollController,
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              itemCount: botState.transcript.length,
              itemBuilder: (context, index) {
                final msg = botState.transcript[index];
                final isBot = msg.sender == 'bot';
                return Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisAlignment: isBot ? MainAxisAlignment.start : MainAxisAlignment.end,
                    children: [
                      if (isBot) ...[
                        CircleAvatar(
                          radius: 14,
                          backgroundColor: const Color(0xFF0284C7).withValues(alpha: 0.3),
                          child: const Icon(Icons.smart_toy, color: Color(0xFF38BDF8), size: 16),
                        ),
                        const SizedBox(width: 8),
                      ],
                      Flexible(
                        child: Container(
                          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                          decoration: BoxDecoration(
                            color: isBot ? const Color(0xFF0F172A) : const Color(0xFF2563EB),
                            borderRadius: BorderRadius.circular(14),
                            border: Border.all(
                              color: isBot ? const Color(0xFF334155) : const Color(0xFF3B82F6),
                              width: 1,
                            ),
                          ),
                          child: Text(
                            msg.text,
                            style: TextStyle(
                              color: isBot ? const Color(0xFFE2E8F0) : Colors.white,
                              fontSize: 13,
                              height: 1.35,
                            ),
                          ),
                        ),
                      ),
                      if (!isBot) ...[
                        const SizedBox(width: 8),
                        CircleAvatar(
                          radius: 14,
                          backgroundColor: const Color(0xFF3B82F6).withValues(alpha: 0.3),
                          child: const Icon(Icons.person, color: Colors.white, size: 16),
                        ),
                      ],
                    ],
                  ),
                );
              },
            ),
          ),

          // Input field
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            decoration: const BoxDecoration(
              color: Color(0xFF0F172A),
              borderRadius: BorderRadius.vertical(bottom: Radius.circular(20)),
            ),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _textController,
                    style: const TextStyle(color: Colors.white, fontSize: 13),
                    decoration: InputDecoration(
                      hintText: botState.mode == BotMode.standby
                          ? 'In standby... Type "hey hero, wake up"'
                          : 'Ask weather, news, reminders...',
                      hintStyle: const TextStyle(color: Color(0xFF64748B), fontSize: 12),
                      filled: true,
                      fillColor: const Color(0xFF1E293B),
                      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(25),
                        borderSide: BorderSide.none,
                      ),
                    ),
                    onSubmitted: (val) {
                      if (val.trim().isNotEmpty) {
                        notifier.sendUserMessage(val);
                        _textController.clear();
                      }
                    },
                  ),
                ),
                const SizedBox(width: 8),
                IconButton.filled(
                  onPressed: () {
                    final text = _textController.text;
                    if (text.trim().isNotEmpty) {
                      notifier.sendUserMessage(text);
                      _textController.clear();
                    }
                  },
                  style: IconButton.styleFrom(
                    backgroundColor: const Color(0xFF0284C7),
                    foregroundColor: Colors.white,
                  ),
                  icon: const Icon(Icons.send, size: 18),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

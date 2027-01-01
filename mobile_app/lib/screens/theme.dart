import 'package:flutter/material.dart';

class AppColors {
  static const bg = Color(0xFF0E0E14);
  static const header = Color(0xFF14141F);
  static const panel = Color(0xFF151520);
  static const item = Color(0xFF1C1C2B);
  static const border = Color(0xFF252538);
  static const streamItem = Color(0xFF172030);
  static const nowPlaying = Color(0xFF22183A);
  static const purple = Color(0xFF9146FF);
  static const purpleDark = Color(0xFF772CE8);
  static const green = Color(0xFF22C55E);
  static const greenBg = Color(0xFF16A34A);
  static const amber = Color(0xFFF59E0B);
  static const amberBg = Color(0xFF9A5009);
  static const red = Color(0xFFEF4444);
  static const redBg = Color(0xFFDC2626);
  static const text = Color(0xFFF3F4F6);
  static const muted = Color(0xFF9898B0);
}

ThemeData buildStudioTheme() {
  return ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    scaffoldBackgroundColor: AppColors.bg,
    colorScheme: const ColorScheme.dark(
      primary: AppColors.purple,
      secondary: AppColors.green,
      surface: AppColors.panel,
      error: AppColors.red,
    ),
    appBarTheme: const AppBarTheme(
      backgroundColor: AppColors.header,
      foregroundColor: AppColors.text,
      elevation: 0,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: AppColors.bg,
      isDense: true,
      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 11),
      hintStyle: const TextStyle(color: AppColors.muted, fontSize: 13),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: AppColors.border),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: AppColors.border),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: AppColors.purple, width: 1.5),
      ),
    ),
  );
}

Widget studioCard({
  required Widget child,
  Color bg = AppColors.panel,
  Color border = AppColors.border,
  EdgeInsetsGeometry padding = const EdgeInsets.all(12),
}) {
  return Container(
    width: double.infinity,
    padding: padding,
    decoration: BoxDecoration(
      color: bg,
      borderRadius: BorderRadius.circular(13),
      border: Border.all(color: border),
    ),
    child: child,
  );
}

Widget statusPill(String text, {Color bg = AppColors.item, Color fg = AppColors.muted}) {
  return Container(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
    decoration: BoxDecoration(
      color: bg,
      borderRadius: BorderRadius.circular(999),
    ),
    child: Text(
      text,
      style: TextStyle(color: fg, fontSize: 11, fontWeight: FontWeight.w700),
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
    ),
  );
}

class AccordionSection extends StatelessWidget {
  final String title;
  final String? badgeText;
  final Color badgeBg;
  final Color badgeFg;
  final Color accentColor;
  final bool expanded;
  final VoidCallback onToggle;
  final Widget child;

  const AccordionSection({
    super.key,
    required this.title,
    required this.expanded,
    required this.onToggle,
    required this.child,
    this.badgeText,
    this.badgeBg = AppColors.item,
    this.badgeFg = AppColors.muted,
    this.accentColor = AppColors.text,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      decoration: BoxDecoration(
        color: AppColors.panel,
        borderRadius: BorderRadius.circular(13),
        border: Border.all(
          color: expanded ? AppColors.purple.withValues(alpha: 0.7) : AppColors.border,
        ),
      ),
      child: Column(
        children: [
          InkWell(
            onTap: onToggle,
            borderRadius: BorderRadius.circular(13),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 11),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      title,
                      style: TextStyle(
                        color: expanded ? Colors.white : accentColor,
                        fontWeight: FontWeight.bold,
                        fontSize: 13.5,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  if (badgeText != null && badgeText!.isNotEmpty) ...[
                    const SizedBox(width: 6),
                    ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 165),
                      child: statusPill(badgeText!, bg: badgeBg, fg: badgeFg),
                    ),
                  ],
                  const SizedBox(width: 6),
                  Icon(
                    expanded ? Icons.keyboard_arrow_up_rounded : Icons.keyboard_arrow_down_rounded,
                    color: expanded ? AppColors.purple : AppColors.muted,
                    size: 22,
                  ),
                ],
              ),
            ),
          ),
          if (expanded)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
              child: child,
            ),
        ],
      ),
    );
  }
}

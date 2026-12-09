package com.insightql.uniauth.admin;

import java.util.Locale;

/**
 * 策略表达式格式化：只做排版，不改语义。
 *
 * <p>规则：关键字大写，`AND` / `OR` 前换行并按括号缩进；单引号内的内容原样保留，
 * 因此 `region IN ('华东','华东 一区')` 里的空格与大小写不会被改动。
 */
public final class PolicyFormatter {

    private PolicyFormatter() {
    }

    public static String format(String condition) {
        if (condition == null || condition.isBlank()) {
            return "";
        }
        String source = condition.trim().replaceAll("\\s+", " ");
        StringBuilder out = new StringBuilder(source.length() + 16);
        int depth = 0;
        int i = 0;
        boolean inQuote = false;
        while (i < source.length()) {
            char current = source.charAt(i);
            if (current == '\'') {
                inQuote = !inQuote;
                out.append(current);
                i++;
                continue;
            }
            if (!inQuote) {
                if (current == '(') {
                    depth++;
                } else if (current == ')') {
                    depth = Math.max(0, depth - 1);
                }
                if (matchesKeyword(source, i, "AND") || matchesKeyword(source, i, "OR")) {
                    String keyword = source.substring(i, i + (matchesKeyword(source, i, "AND") ? 3 : 2));
                    out.append('\n').append("  ".repeat(depth)).append(keyword.toUpperCase(Locale.ROOT));
                    i += keyword.length();
                    continue;
                }
                if (matchesKeyword(source, i, "IN") || matchesKeyword(source, i, "NOT")
                        || matchesKeyword(source, i, "LIKE") || matchesKeyword(source, i, "BETWEEN")) {
                    String keyword = readWord(source, i);
                    out.append(keyword.toUpperCase(Locale.ROOT));
                    i += keyword.length();
                    continue;
                }
            }
            out.append(current);
            i++;
        }
        return out.toString().replaceAll("\\s+\\n", "\n").trim();
    }

    private static boolean matchesKeyword(String source, int index, String keyword) {
        if (!source.regionMatches(true, index, keyword, 0, keyword.length())) {
            return false;
        }
        boolean leftOk = index == 0 || !Character.isLetterOrDigit(source.charAt(index - 1));
        int end = index + keyword.length();
        boolean rightOk = end >= source.length() || !Character.isLetterOrDigit(source.charAt(end));
        return leftOk && rightOk;
    }

    private static String readWord(String source, int index) {
        int end = index;
        while (end < source.length() && Character.isLetter(source.charAt(end))) {
            end++;
        }
        return source.substring(index, end);
    }
}

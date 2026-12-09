package com.insightql.uniauth.admin;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

/** 策略格式化只改排版：关键字大写、布尔连接换行缩进，引号内原样。 */
class PolicyFormatterTest {

    @Test
    void formatsBooleanOperatorsWithIndent() {
        String formatted = PolicyFormatter.format(
                "region = '华东' and (level in ('A','B') or amount>100) and status='active'");
        assertThat(formatted).isEqualTo("""
                region = '华东'
                AND (level IN ('A','B')
                  OR amount>100)
                AND status='active'""");
    }

    @Test
    void keepsQuotedContentUntouched() {
        String formatted = PolicyFormatter.format("name = 'a and b' AND city = 'SuZhou'");
        assertThat(formatted).contains("'a and b'").contains("'SuZhou'");
        assertThat(formatted).startsWith("name = 'a and b'");
    }

    @Test
    void doesNotSplitKeywordsInsideIdentifiers() {
        String formatted = PolicyFormatter.format("brand_name = 'ORANGE' and order_id > 0");
        assertThat(formatted).isEqualTo("brand_name = 'ORANGE'\nAND order_id > 0");
    }

    @Test
    void blankInputStaysEmpty() {
        assertThat(PolicyFormatter.format(null)).isEmpty();
        assertThat(PolicyFormatter.format("   ")).isEmpty();
    }
}
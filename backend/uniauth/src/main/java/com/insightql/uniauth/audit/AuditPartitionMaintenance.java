package com.insightql.uniauth.audit;

import java.time.YearMonth;
import jakarta.annotation.PostConstruct;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * 审计分区维护：保证当月与下月的 {@code audit_event} 月分区存在，避免跨月写入落到父表。
 *
 * <p>建分区需要 owner 权限，因此这里用迁移账号（owner）单独建一条 JDBC 连接，
 * 不走应用账号（uniauth_app 只有 INSERT/SELECT）。分区名与时间边界由 {@link YearMonth}
 * 推导，不接受外部输入；新分区显式 REVOKE UPDATE/DELETE，与 V3 默认特权兜底双保险。
 */
@Component
public class AuditPartitionMaintenance {

    private static final Logger LOG = LoggerFactory.getLogger(AuditPartitionMaintenance.class);

    private final JdbcTemplate ownerJdbc;

    public AuditPartitionMaintenance(
            @Value("${spring.datasource.url}") String url,
            @Value("${UNIAUTH_DB_MIGRATOR_USER:uniauth_owner}") String ownerUser,
            @Value("${UNIAUTH_DB_MIGRATOR_PASSWORD:dev_uniauth_pwd}") String ownerPassword) {
        DriverManagerDataSource dataSource = new DriverManagerDataSource(url, ownerUser, ownerPassword);
        this.ownerJdbc = new JdbcTemplate(dataSource);
    }

    /** 启动即补齐一次，防止停机跨月后首条审计写不进分区。 */
    @PostConstruct
    public void ensureOnStartup() {
        ensureCurrentAndNext();
    }

    /** 每日 03:00 巡检；分区已存在时 CREATE IF NOT EXISTS 跳过。 */
    @Scheduled(cron = "0 0 3 * * ?")
    public void ensureScheduled() {
        ensureCurrentAndNext();
    }

    void ensureCurrentAndNext() {
        YearMonth now = YearMonth.now();
        ensurePartition(now);
        ensurePartition(now.plusMonths(1));
    }

    private void ensurePartition(YearMonth month) {
        String suffix = month.toString().replace("-", "_");
        String start = month.atDay(1).toString();
        String end = month.plusMonths(1).atDay(1).toString();
        String table = "uniauth.audit_event_" + suffix;
        ownerJdbc.execute(
                "CREATE TABLE IF NOT EXISTS " + table
                        + " PARTITION OF uniauth.audit_event FOR VALUES FROM ('" + start + "') TO ('" + end + "')");
        ownerJdbc.execute("REVOKE UPDATE, DELETE ON TABLE " + table + " FROM uniauth_app");
        LOG.debug("审计分区已确认 {}", table);
    }
}

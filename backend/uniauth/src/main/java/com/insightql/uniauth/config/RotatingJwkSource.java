package com.insightql.uniauth.config;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.jwk.JWK;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.KeyUse;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.source.JWKSource;
import com.nimbusds.jose.proc.SecurityContext;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.PosixFilePermission;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.NoSuchAlgorithmException;
import java.security.interfaces.RSAPrivateKey;
import java.security.interfaces.RSAPublicKey;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * 可轮换的签名密钥源（P1-34）：私钥落盘，重启不失效；到期生成新 kid，旧 kid 至少保留
 * {@code overlap-hours}，保证轮换窗口内旧令牌仍可验签。
 *
 * <p>落在文件而不是库里：认证中心启动即可签发，不依赖数据库可用；多实例部署时改为共享 KMS
 * 或数据库表，接口不变。文件权限收紧到 600（POSIX 平台）。
 */
@Component
public class RotatingJwkSource implements JWKSource<SecurityContext> {

    private static final Logger log = LoggerFactory.getLogger(RotatingJwkSource.class);
    private static final TypeReference<List<StoredKey>> STORED_TYPE = new TypeReference<>() { };

    private final Path path;
    private final Duration rotation;
    private final Duration overlap;
    private final ObjectMapper mapper = new ObjectMapper().findAndRegisterModules();
    private final Clock clock;

    private volatile List<RSAKey> keys = List.of();
    private volatile Instant nextRotation = Instant.MIN;

    @Autowired
    public RotatingJwkSource(
            @Value("${uniauth.jwks.path:./data/jwks.json}") String path,
            @Value("${uniauth.jwks.rotation-hours:24}") long rotationHours,
            @Value("${uniauth.jwks.overlap-hours:24}") long overlapHours) {
        this(Path.of(path), Duration.ofHours(Math.max(rotationHours, 1)),
                Duration.ofHours(Math.max(overlapHours, 1)), Clock.systemUTC());
    }

    RotatingJwkSource(Path path, Duration rotation, Duration overlap, Clock clock) {
        this.path = path;
        this.rotation = rotation;
        this.overlap = overlap;
        this.clock = clock;
        refresh();
    }

    @Override
    public List<com.nimbusds.jose.jwk.JWK> get(
            com.nimbusds.jose.jwk.JWKSelector selector, SecurityContext context) {
        maybeRotate();
        List<JWK> published = keys.stream().map(key -> (JWK) key).toList();
        List<JWK> selected = selector.select(new JWKSet(published));
        if (selected.size() <= 1 || keys.isEmpty()) {
            return selected;
        }
        // 轮换重叠期会有多把同算法（RS256）密钥同时发布：签发只能认最新一把，
        // 否则 NimbusJwtEncoder 无法在多把密钥里选，直接抛
        // JwtEncodingException（Failed to select a key since there are multiple…），
        // 表现就是 /oauth/token 500、前端统一看到「登录已过期」。
        // 验签侧按 kid 精确匹配，命中一把时不会走到这里。
        String active = keys.getFirst().getKeyID();
        List<JWK> narrowed = selected.stream()
                .filter(key -> active.equals(key.getKeyID()))
                .toList();
        return narrowed.isEmpty() ? selected : narrowed;
    }

    /** 当前对外发布的公钥集合，按新到旧排列。 */
    public JWKSet publicJwkSet() {
        maybeRotate();
        return new JWKSet(keys.stream().map(key -> (JWK) key.toPublicJWK()).toList());
    }

    public String activeKid() {
        maybeRotate();
        return keys.isEmpty() ? "" : keys.getFirst().getKeyID();
    }

    private synchronized void maybeRotate() {
        if (Instant.now(clock).isBefore(nextRotation)) {
            return;
        }
        refresh();
    }

    private synchronized void refresh() {
        Instant now = Instant.now(clock);
        List<StoredKey> stored = read();
        boolean needNew = stored.isEmpty()
                || !now.isBefore(stored.getFirst().createdAt().plus(rotation));
        List<StoredKey> alive = new ArrayList<>();
        if (needNew) {
            alive.add(new StoredKey(UUID.randomUUID().toString(), now, generate()));
        }
        for (StoredKey key : stored) {
            if (now.isBefore(key.createdAt().plus(overlap))) {
                alive.add(key);
            }
        }
        alive.sort(Comparator.comparing(StoredKey::createdAt).reversed());
        write(alive);
        keys = alive.stream().map(StoredKey::rsaKey).toList();
        nextRotation = needNew ? now.plus(rotation) : alive.getFirst().createdAt().plus(rotation);
        log.info("jwks refreshed: active={} published={} next_rotation={}",
                alive.getFirst().kid(), alive.size(), nextRotation);
    }

    private List<StoredKey> read() {
        if (!Files.exists(path)) {
            return List.of();
        }
        try {
            List<StoredKey> stored = mapper.readValue(path.toFile(), STORED_TYPE);
            return stored == null ? List.of() : stored;
        } catch (IOException exception) {
            throw new IllegalStateException("读取签名密钥失败: " + path, exception);
        }
    }

    private void write(List<StoredKey> stored) {
        try {
            Path parent = path.toAbsolutePath().getParent();
            if (parent != null) {
                Files.createDirectories(parent);
            }
            Path temp = Files.createTempFile(parent, "jwks", ".tmp");
            mapper.writerWithDefaultPrettyPrinter().writeValue(temp.toFile(), stored);
            restrict(temp);
            Files.move(temp, path, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (IOException exception) {
            throw new IllegalStateException("写入签名密钥失败: " + path, exception);
        }
    }

    private void restrict(Path file) {
        try {
            Files.setPosixFilePermissions(file, Set.of(
                    PosixFilePermission.OWNER_READ, PosixFilePermission.OWNER_WRITE));
        } catch (UnsupportedOperationException | IOException ignored) {
            // Windows 不支持 POSIX 权限；生产用 KMS 托管，开发环境接受默认 ACL。
        }
    }

    private static RSAKey generate() {
        try {
            KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
            generator.initialize(2048);
            KeyPair pair = generator.generateKeyPair();
            return new RSAKey.Builder((RSAPublicKey) pair.getPublic())
                    .privateKey((RSAPrivateKey) pair.getPrivate())
                    .algorithm(JWSAlgorithm.RS256)
                    .keyUse(KeyUse.SIGNATURE)
                    .build();
        } catch (NoSuchAlgorithmException exception) {
            throw new IllegalStateException("当前 JDK 不支持 RSA", exception);
        }
    }

    /** 落盘结构：kid、创建时间、完整 JWK（含私钥），避免重启换钥导致全员掉线。 */
    record StoredKey(String kid, Instant createdAt, Map<String, Object> jwk) {

        StoredKey {
            if (jwk != null) {
                jwk.put("kid", kid);
            }
        }

        StoredKey(String kid, Instant createdAt, RSAKey key) {
            this(kid, createdAt, new LinkedHashMap<>(key.toJSONObject()));
        }

        RSAKey rsaKey() {
            try {
                RSAKey key = RSAKey.parse(jwk);
                if (key.getAlgorithm() == null) {
                    // 兼容早期落盘文件：缺 alg/use 时补 RS256，否则编码器选不中密钥
                    return new RSAKey.Builder(key)
                            .algorithm(JWSAlgorithm.RS256)
                            .keyUse(KeyUse.SIGNATURE)
                            .build();
                }
                return key;
            } catch (java.text.ParseException exception) {
                throw new IllegalStateException("签名密钥格式不正确: " + kid, exception);
            }
        }
    }
}

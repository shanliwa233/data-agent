package com.insightql.uniauth.config;

import static org.assertj.core.api.Assertions.assertThat;

import com.nimbusds.jose.jwk.JWK;
import com.nimbusds.jose.jwk.JWKMatcher;
import com.nimbusds.jose.jwk.JWKSelector;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jwt.SignedJWT;
import java.nio.file.Path;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.security.oauth2.jose.jws.SignatureAlgorithm;
import org.springframework.security.oauth2.jwt.JwtClaimsSet;
import org.springframework.security.oauth2.jwt.JwtEncoderParameters;
import org.springframework.security.oauth2.jwt.JwsHeader;
import org.springframework.security.oauth2.jwt.NimbusJwtEncoder;
import org.junit.jupiter.api.io.TempDir;

class RotatingJwkSourceTest {

    private static final Instant T0 = Instant.parse("2026-12-09T00:00:00Z");

    private static Clock at(Instant instant) {
        return Clock.fixed(instant, ZoneOffset.UTC);
    }

    @Test
    void persistsKeyAcrossRestart(@TempDir Path dir) {
        Path file = dir.resolve("jwks.json");
        RotatingJwkSource first = new RotatingJwkSource(file, Duration.ofHours(1), Duration.ofHours(48), at(T0));
        String kid = first.activeKid();
        assertThat(kid).isNotBlank();

        RotatingJwkSource restarted = new RotatingJwkSource(
                file, Duration.ofHours(1), Duration.ofHours(48), at(T0.plus(Duration.ofMinutes(10))));
        assertThat(restarted.activeKid()).isEqualTo(kid);
        assertThat(restarted.publicJwkSet().getKeys()).hasSize(1);
    }

    @Test
    void rotationKeepsOldKidForOverlapWindow(@TempDir Path dir) {
        Path file = dir.resolve("jwks.json");
        RotatingJwkSource first = new RotatingJwkSource(file, Duration.ofHours(1), Duration.ofHours(48), at(T0));
        String oldKid = first.activeKid();

        // 2 小时后新进程触发轮换：新 kid 生效，旧 kid 仍在发布集合里
        RotatingJwkSource rotated = new RotatingJwkSource(
                file, Duration.ofHours(1), Duration.ofHours(48), at(T0.plus(Duration.ofHours(2))));
        String newKid = rotated.activeKid();
        assertThat(newKid).isNotEqualTo(oldKid);
        assertThat(rotated.publicJwkSet().getKeys()).hasSize(2);

        JWKSelector byOldKid = new JWKSelector(new JWKMatcher.Builder().keyID(oldKid).build());
        List<JWK> found = rotated.get(byOldKid, null);
        assertThat(found).hasSize(1);
        assertThat(found.getFirst().getKeyID()).isEqualTo(oldKid);
    }

    @Test
    void overlapExpiredKeyIsDropped(@TempDir Path dir) {
        Path file = dir.resolve("jwks.json");
        RotatingJwkSource first = new RotatingJwkSource(file, Duration.ofHours(1), Duration.ofHours(2), at(T0));
        String oldKid = first.activeKid();

        RotatingJwkSource rotated = new RotatingJwkSource(
                file, Duration.ofHours(1), Duration.ofHours(2), at(T0.plus(Duration.ofHours(3))));
        List<JWK> found = rotated.get(
                new JWKSelector(new JWKMatcher.Builder().keyID(oldKid).build()), null);
        assertThat(found).isEmpty();
        assertThat(rotated.publicJwkSet().getKeys()).hasSize(1);
    }

    @Test
    void encoderCanSignWithRotatingKey(@TempDir Path dir) {
        RotatingJwkSource source = new RotatingJwkSource(
                dir.resolve("jwks.json"), Duration.ofHours(1), Duration.ofHours(24), at(T0));
        NimbusJwtEncoder encoder = new NimbusJwtEncoder(source);
        JwsHeader header = JwsHeader.with(SignatureAlgorithm.RS256).build();
        JwtClaimsSet claims = JwtClaimsSet.builder().subject("sub_10002").build();
        String token = encoder.encode(JwtEncoderParameters.from(header, claims)).getTokenValue();
        assertThat(token).isNotBlank();
    }

    /**
     * 轮换重叠期会有两把 RS256 同时发布：签发必须仍能用最新 kid 出令牌。
     * 回归的是线上事故——两把密钥时 /oauth/token 500，表现为前端一直「登录已过期」。
     */
    @Test
    void encoderSignsWithActiveKidWhileOldKeyIsStillPublished(@TempDir Path dir)
            throws Exception {
        Path file = dir.resolve("jwks.json");
        RotatingJwkSource first = new RotatingJwkSource(
                file, Duration.ofHours(1), Duration.ofHours(48), at(T0));
        String oldKid = first.activeKid();

        RotatingJwkSource rotated = new RotatingJwkSource(
                file, Duration.ofHours(1), Duration.ofHours(48), at(T0.plus(Duration.ofHours(2))));
        String newKid = rotated.activeKid();
        assertThat(newKid).isNotEqualTo(oldKid);
        assertThat(rotated.publicJwkSet().getKeys()).hasSize(2);

        NimbusJwtEncoder encoder = new NimbusJwtEncoder(rotated);
        String token = encoder
                .encode(JwtEncoderParameters.from(
                        JwsHeader.with(SignatureAlgorithm.RS256).build(),
                        JwtClaimsSet.builder().subject("sub_10002").build()))
                .getTokenValue();

        assertThat(SignedJWT.parse(token).getHeader().getKeyID()).isEqualTo(newKid);
    }

    @Test
    void publishedSetNeverContainsPrivateKeyMaterial(@TempDir Path dir) {
        RotatingJwkSource source = new RotatingJwkSource(
                dir.resolve("jwks.json"), Duration.ofHours(1), Duration.ofHours(24), at(T0));
        JWKSet published = source.publicJwkSet();
        assertThat(published.toJSONObject().toString()).doesNotContain("\"d\"");
    }
}
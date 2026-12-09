package com.insightql.uniauth.config;

import com.insightql.uniauth.auth.AuditedLoginFailureHandler;
import com.insightql.uniauth.auth.AuditedLoginSuccessHandler;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.util.matcher.AntPathRequestMatcher;

/**
 * 浏览器侧安全链：自定义登录页（认证中心自己的，不是业务系统）、form 登录、JSON 401。
 * 业务系统只做 302 跳转，绝不出现密码表单。
 */
@Configuration
@EnableWebSecurity
public class DefaultSecurityConfig {

    @Bean
    public PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder();
    }

    @Bean
    public SecurityFilterChain defaultSecurityFilterChain(
            HttpSecurity http,
            AuditedLoginSuccessHandler successHandler,
            AuditedLoginFailureHandler failureHandler,
            JsonAuthenticationEntryPoint entryPoint) throws Exception {
        http
                .authorizeHttpRequests(authorize -> authorize
                        .requestMatchers("/", "/login", "/error", "/css/**", "/favicon.ico").permitAll()
                        .anyRequest().authenticated())
                .formLogin(formLogin -> formLogin
                        .loginPage("/login")
                        .loginProcessingUrl("/login")
                        .successHandler(successHandler)
                        .failureHandler(failureHandler)
                        .permitAll())
                .oauth2ResourceServer(resourceServer -> resourceServer
                        .jwt(Customizer.withDefaults())
                        .authenticationEntryPoint(entryPoint))
                .exceptionHandling(exceptions -> exceptions
                        .defaultAuthenticationEntryPointFor(entryPoint, new AntPathRequestMatcher("/oauth/**"))
                        .defaultAuthenticationEntryPointFor(entryPoint, new AntPathRequestMatcher("/api/**")))
                .csrf(csrf -> csrf.ignoringRequestMatchers("/oauth/logout"))
                .logout(logout -> logout
                        .logoutUrl("/logout")
                        .logoutSuccessUrl("/login?logout"))
                .headers(headers -> headers
                        .contentSecurityPolicy(csp -> csp.policyDirectives(
                                "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"))
                        .frameOptions(frameOptions -> frameOptions.deny()));
        return http.build();
    }
}

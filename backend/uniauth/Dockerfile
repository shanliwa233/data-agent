# UniAuth 统一认证中心（JDK 21 + Spring Boot 3.5）
# 构建上下文：backend/uniauth

FROM maven:3.9-eclipse-temurin-21 AS build

WORKDIR /build

COPY pom.xml ./
RUN mvn -q -B dependency:go-offline

# checkstyle / spotbugs 的规则文件按 ${project.basedir}/config 解析，
# 只拷 pom 与 src 时 mvn package 会在 checkstyle:check 阶段直接失败
COPY config ./config
COPY src ./src
RUN mvn -q -B -DskipTests package

FROM eclipse-temurin:21-jre

WORKDIR /app

COPY --from=build /build/target/uniauth-*.jar /app/app.jar

EXPOSE 8081

# JRE 镜像没有 wget/curl，用 bash 的 /dev/tcp 探端口
HEALTHCHECK --interval=10s --timeout=3s --retries=10 --start-period=20s \
    CMD ["bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/8081"]

ENTRYPOINT ["java", "-jar", "/app/app.jar"]

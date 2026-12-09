# UniAuth 统一认证中心（JDK 21 + Spring Boot 3.5）
# 构建上下文：backend/uniauth

FROM maven:3.9-eclipse-temurin-21 AS build

WORKDIR /build

COPY pom.xml ./
RUN mvn -q -B dependency:go-offline

COPY src ./src
RUN mvn -q -B -DskipTests package

FROM eclipse-temurin:21-jre

WORKDIR /app

COPY --from=build /build/target/uniauth-*.jar /app/app.jar

EXPOSE 8081

HEALTHCHECK --interval=10s --timeout=3s --retries=10 --start-period=20s \
    CMD ["sh", "-c", "wget -qO- http://127.0.0.1:8081/ >/dev/null 2>&1"]

ENTRYPOINT ["java", "-jar", "/app/app.jar"]

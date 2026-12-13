# syntax=docker/dockerfile:1
# Template for every Spring Boot service. Build from the repository root:
#   docker build -f docker/java.Dockerfile --build-arg SERVICE=gateway-auth .
# Tests run in the pipeline before this build, so they are skipped here.
FROM maven:3.9-eclipse-temurin-21 AS build
ARG SERVICE
WORKDIR /src
COPY services/${SERVICE}/pom.xml .
RUN --mount=type=cache,target=/root/.m2,sharing=locked mvn -B -q dependency:go-offline
COPY services/${SERVICE}/src/main src/main
RUN --mount=type=cache,target=/root/.m2,sharing=locked mvn -B -q -DskipTests package \
    && java -Djarmode=tools -jar target/app.jar extract --layers --destination /out

FROM eclipse-temurin:21-jre-alpine AS runtime
# A new OS_REFRESH value reruns the upgrade instead of reusing the cache.
ARG OS_REFRESH
RUN apk upgrade --no-cache && adduser -D -H -u 10001 app
WORKDIR /app
# Most stable layers first, so a code change re-uploads only the last one.
COPY --from=build /out/dependencies/ ./
COPY --from=build /out/spring-boot-loader/ ./
COPY --from=build /out/snapshot-dependencies/ ./
COPY --from=build /out/application/ ./
ENV JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=55 -XX:+UseSerialGC -XX:+ExitOnOutOfMemoryError"
USER 10001
EXPOSE 8080
ENTRYPOINT ["java", "-jar", "app.jar"]

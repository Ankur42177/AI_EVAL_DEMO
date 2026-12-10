# Spring Boot gateway. Multi-stage: build the jar with Maven, run it on a JRE only.
#   docker build -t kev-gateway gateway && docker run -p 8080:8080 kev-gateway

FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
RUN mvn -q -B dependency:go-offline          # cached until pom.xml changes
COPY src ./src
RUN mvn -q -B package -DskipTests

FROM eclipse-temurin:21-jre
RUN useradd --create-home --uid 10001 app && mkdir -p /app/data && chown app:app /app/data
WORKDIR /app
COPY --from=build /src/target/kev-gateway.jar app.jar
USER app
ENV GATEWAY_TICKETS_PATH=/app/data/tickets.json
EXPOSE 8080
# MaxRAMPercentage: size the heap from the container's memory limit, not the host's.
ENTRYPOINT ["java", "-XX:MaxRAMPercentage=75", "-jar", "/app/app.jar"]

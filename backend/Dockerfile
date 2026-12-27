FROM maven:3.9-eclipse-temurin-17 AS build
WORKDIR /src
COPY pom.xml .
COPY src src
RUN set -eu; for attempt in 1 2 3 4; do \
      if mvn -B -U clean package; then break; fi; \
      if [ "$attempt" -eq 4 ]; then exit 1; fi; sleep "$((attempt * 20))"; \
    done
FROM eclipse-temurin:17-jre
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build /src/target/bankflow-0.1.0.jar app.jar
USER 10001:10001
ENTRYPOINT ["java","-jar","app.jar"]

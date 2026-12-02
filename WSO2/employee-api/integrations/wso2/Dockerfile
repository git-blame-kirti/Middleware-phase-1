FROM wso2/wso2mi:4.5.0 AS mi-base
FROM eclipse-temurin:17-jdk AS extension-build
COPY --from=mi-base /home/wso2carbon/wso2mi-4.5.0/wso2/components/plugins/ /mi-plugins/
COPY java/ /src/
RUN mkdir -p /classes && javac --release 17 -cp '/mi-plugins/*' -d /classes $(find /src -name '*.java') && jar --create --file /wso2-evaluation-transport.jar -C /classes .
FROM mi-base
COPY --from=extension-build --chown=wso2carbon:wso2 /wso2-evaluation-transport.jar /home/wso2carbon/wso2mi-4.5.0/lib/
COPY --chown=wso2carbon:wso2 synapse-configs/ /home/wso2carbon/wso2mi-4.5.0/repository/deployment/server/synapse-configs/

package io.lexledger.audit;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;

@SpringBootApplication
@ConfigurationPropertiesScan
public class ReviewAuditApplication {

    public static void main(String[] args) {
        SpringApplication.run(ReviewAuditApplication.class, args);
    }
}

package dev.kevanalyst.gateway.tickets;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

public record CreateTicketRequest(
        @NotBlank @Pattern(regexp = "CVE-\\d{4}-\\d{4,}") String cveId,
        @NotBlank @Size(max = 500) String summary) {
}

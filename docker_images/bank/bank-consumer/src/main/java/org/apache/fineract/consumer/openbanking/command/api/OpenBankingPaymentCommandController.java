/* Licensed under the Apache License, Version 2.0. See LICENSE. */
package org.apache.fineract.consumer.openbanking.command.api;

import jakarta.validation.Valid;
import java.util.UUID;
import org.apache.fineract.consumer.infrastructure.web.data.ConsumerHeaders;
import org.apache.fineract.consumer.openbanking.command.data.OpenBankingPaymentCommandData;
import org.apache.fineract.consumer.openbanking.command.data.OpenBankingPaymentCommandRequest;
import org.apache.fineract.consumer.openbanking.command.service.OpenBankingPaymentCommandService;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.security.oauth2.jwt.JwtException;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/openbanking/payments")
public class OpenBankingPaymentCommandController {
    private final OpenBankingPaymentCommandService service;
    private final JwtDecoder decoder;

    public OpenBankingPaymentCommandController(OpenBankingPaymentCommandService service,
            @Qualifier("openbankingTokenJwtDecoder") JwtDecoder decoder) {
        this.service = service;
        this.decoder = decoder;
    }

    @GetMapping("/{id}")
    public OpenBankingPaymentCommandData status(@AuthenticationPrincipal Jwt jwt, @PathVariable UUID id) {
        return service.status(jwt, id);
    }

    @PostMapping
    public OpenBankingPaymentCommandData debit(@AuthenticationPrincipal Jwt jwt,
            @RequestHeader(ConsumerHeaders.IDEMPOTENCY_KEY) UUID requestId,
            @Valid @RequestBody OpenBankingPaymentCommandRequest request) {
        return service.debit(jwt, requestId, request);
    }

    @PostMapping("/payouts")
    public OpenBankingPaymentCommandData payout(@AuthenticationPrincipal Jwt jwt,
            @RequestHeader(ConsumerHeaders.IDEMPOTENCY_KEY) UUID requestId,
            @RequestHeader("X-Payout-Client-Token") String clientToken,
            @Valid @RequestBody OpenBankingPaymentCommandRequest request) {
        try {
            return service.payout(jwt, decoder.decode(clientToken), requestId, request);
        } catch (JwtException invalidToken) {
            throw new AccessDeniedException("A valid payout partner token is required");
        }
    }
}

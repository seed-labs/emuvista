/* Licensed under the Apache License, Version 2.0. See LICENSE. */
package org.apache.fineract.consumer.infrastructure.fineractclient.service;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import org.springframework.cloud.openfeign.FeignClient;
import org.springframework.web.bind.annotation.*;

/** Native core operations; credentials remain in the bank backend. */
@FeignClient(name = "customerOpening", url = "${fineract.client.base-url}")
public interface CustomerOpeningClient {
    record Statement(Long clientId, List<Posting> transactions) {
        public Statement {
            if (transactions == null) transactions = List.of();
        }
    }
    record Posting(long id, String externalId, LocalDate date, TransactionType transactionType,
            BigDecimal amount, Boolean reversed, Boolean isReversal, Transfer transfer, String note) {
        public boolean wasReversed() {
            return Boolean.TRUE.equals(reversed) || Boolean.TRUE.equals(isReversal)
                    || (transfer != null && Boolean.TRUE.equals(transfer.reversed()));
        }
    }
    record TransactionType(int id, String value) { }
    record Transfer(String transferDescription, Boolean reversed) { }

    @GetMapping("/v1/clients/external-id/{externalId}")
    Map<String, Object> client(@PathVariable("externalId") String externalId);
    @PostMapping("/v1/clients")
    Map<String, Object> createClient(@RequestBody Map<String, Object> request);
    @GetMapping("/v1/savingsproducts")
    List<Map<String, Object>> products();
    @GetMapping("/v1/savingsaccounts/external-id/{externalId}")
    Map<String, Object> accountByReference(@PathVariable("externalId") String externalId);
    @GetMapping("/v1/savingsaccounts/{id}")
    Map<String, Object> account(@PathVariable("id") Long id);
    @GetMapping("/v1/savingsaccounts/{id}?associations=transactions")
    Statement statement(@PathVariable("id") Long id);
    @PostMapping("/v1/savingsaccounts")
    Map<String, Object> createAccount(@RequestBody Map<String, Object> request);
    @PostMapping("/v1/savingsaccounts/{id}")
    Map<String, Object> accountCommand(@PathVariable("id") Long id, @RequestParam("command") String command,
            @RequestBody Map<String, Object> request);
    @PutMapping("/v1/savingsaccounts/{id}")
    Map<String, Object> updateAccount(@PathVariable("id") Long id, @RequestBody Map<String, Object> request);
}

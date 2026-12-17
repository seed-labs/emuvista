/* Licensed under the Apache License, Version 2.0. See LICENSE. */
package org.apache.fineract.consumer.opening;

import com.fasterxml.jackson.annotation.JsonIgnore;
import com.fasterxml.jackson.annotation.JsonInclude;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.Pattern;
import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;
import lombok.RequiredArgsConstructor;
import org.apache.fineract.consumer.cards.BankCard;
import org.apache.fineract.consumer.cards.BankCardRepository;
import org.apache.fineract.consumer.infrastructure.fineractclient.service.CustomerOpeningClient;
import org.apache.fineract.consumer.infrastructure.fineractclient.service.CustomerOpeningClient.Posting;
import org.apache.fineract.consumer.openbanking.command.domain.OpenBankingPaymentCommandEntity;
import org.apache.fineract.consumer.openbanking.command.repository.OpenBankingPaymentCommandRepository;
import org.apache.fineract.consumer.summary.query.data.SavingsSummaryItemQueryData;
import org.apache.fineract.consumer.summary.query.service.SummaryQueryService;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.HttpStatus;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.ModelAttribute;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequiredArgsConstructor
public class CustomerTransactionsController {
    private final CustomerOpeningService opening;
    private final SummaryQueryService summary;
    private final CustomerOpeningClient core;
    private final OpenBankingPaymentCommandRepository payments;
    private final BankCardRepository cards;

    @JsonInclude(JsonInclude.Include.NON_NULL)
    public record Transaction(String account, LocalDate date, String type, String direction, BigDecimal amount,
            String currency, String status, String card, String platform, String payeeName, String description, Instant created,
            @JsonIgnore long sequence, @JsonIgnore UUID cardId) { }

    @JsonInclude(JsonInclude.Include.ALWAYS)
    public record Page(List<Transaction> transactions, int total, Integer nextBefore) { }

    public record Query(String account, UUID cardId, @Pattern(regexp = "in|out") String direction,
            @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate from,
            @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate to,
            String payee, String keyword, String status,
            @Min(1) @Max(100) Integer limit, @Min(1) Integer before) {
        boolean matches(Transaction row) {
            return (cardId == null || cardId.equals(row.cardId()))
                    && (direction == null || direction.equals(row.direction()))
                    && (from == null || !row.date().isBefore(from))
                    && (to == null || !row.date().isAfter(to))
                    && (status == null || status.equals(row.status()))
                    && (payee == null || contains(row.payeeName(), payee))
                    && (keyword == null || contains(row.type(), keyword) || contains(row.description(), keyword)
                            || contains(row.platform(), keyword) || contains(row.payeeName(), keyword));
        }

        private static boolean contains(String text, String term) {
            return text != null && text.toLowerCase(Locale.ROOT).contains(term.toLowerCase(Locale.ROOT));
        }
    }

    @GetMapping("/api/v1/transactions")
    public Page history(@AuthenticationPrincipal Jwt jwt, @Valid @ModelAttribute Query query) {
        var customer = opening.customer(jwt);
        var accounts = summary.getAccountsSummary(jwt).getSavings().stream()
                .filter(a -> query.account() == null || query.account().equals(a.getAccountNo())).toList();
        if (accounts.isEmpty()) {
            if (query.account() != null) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Account not found");
            return new Page(List.of(), 0, null);
        }

        var ids = accounts.stream().map(SavingsSummaryItemQueryData::getId).toList();
        var attempts = payments.findByFromAccountIdInOrderByCreatedAtDesc(ids).stream()
                .collect(Collectors.groupingBy(OpenBankingPaymentCommandEntity::getFromAccountId));
        var numbers = cards.findByOwnerEmailIgnoreCaseOrderByCardNumberAsc(customer.getEmail()).stream()
                .collect(Collectors.toMap(BankCard::getId, BankCard::getCardNumber));
        var rows = new ArrayList<Transaction>();
        for (var account : accounts) {
            var statement = core.statement(account.getId());
            if (!customer.getFineractClientId().equals(statement.clientId())) {
                throw new AccessDeniedException("Account belongs to another customer");
            }
            append(rows, account, statement.transactions(), attempts.getOrDefault(account.getId(), List.of()), numbers);
        }
        rows.removeIf(row -> !query.matches(row));
        // The core supplies a booking date, without a time. Order posted entries by ledger number
        // and put unposted attempts for the same day first, ordered by request time.
        rows.sort(Comparator.comparing(Transaction::date)
                .thenComparingLong(Transaction::sequence)
                .thenComparing(Transaction::created, Comparator.nullsFirst(Comparator.naturalOrder())).reversed());

        // Count from the oldest match so newer arrivals do not shift the next page.
        int total = rows.size();
        int start = query.before() == null ? 0 : Math.max(0, total - query.before() + 1);
        int end = Math.min(total, start + (query.limit() == null ? 10 : query.limit()));
        return new Page(rows.subList(start, end), total, end < total ? total - end + 1 : null);
    }

    private static void append(List<Transaction> rows, SavingsSummaryItemQueryData account,
            List<Posting> postings, List<OpenBankingPaymentCommandEntity> attempts, Map<UUID, String> numbers) {
        // The bank can post a debit before the payment service receives its transaction number.
        var byNumber = new HashMap<Long, OpenBankingPaymentCommandEntity>();
        var byReference = new HashMap<String, OpenBankingPaymentCommandEntity>();
        for (var payment : attempts) {
            if (payment.getTransactionId() != null) byNumber.put(payment.getTransactionId(), payment);
            byReference.put(payment.getId().toString(), payment);
        }
        for (var posting : postings) {
            var payment = byNumber.getOrDefault(posting.id(), byReference.get(posting.externalId()));
            if (payment != null) byReference.remove(payment.getId().toString());
            var transfer = posting.transfer();
            boolean reversed = posting.wasReversed();
            String direction = reversed ? null : direction(posting.transactionType().id());
            if (payment != null) {
                rows.add(cardTransaction(account, payment, numbers.get(payment.getBankCardId()), posting,
                        reversed ? "reversed" : "completed", direction));
            } else {
                rows.add(new Transaction(account.getAccountNo(), posting.date(),
                        transfer == null ? posting.transactionType().value() : "Bank transfer",
                        direction, posting.amount(), account.getCurrency(), reversed ? "reversed" : "completed",
                        null, null, null, transfer == null ? posting.note() : transfer.transferDescription(),
                        null, posting.id(), null));
            }
        }
        // Unconfirmed attempts are visible in history but never count as posted spending.
        for (var payment : attempts) {
            if (!byReference.containsKey(payment.getId().toString())) continue;
            String status = "completed".equals(payment.getStatus()) ? "needs_review" : payment.getStatus();
            rows.add(cardTransaction(account, payment, numbers.get(payment.getBankCardId()), null, status, null));
        }
    }

    private static Transaction cardTransaction(SavingsSummaryItemQueryData account, OpenBankingPaymentCommandEntity payment,
            String card, Posting posting, String status, String direction) {
        return new Transaction(account.getAccountNo(),
                posting == null ? LocalDate.ofInstant(payment.getCreatedAt(), ZoneOffset.UTC) : posting.date(),
                payment.isPayout() ? "Card payout" : "Card payment", direction,
                posting == null ? payment.getAmount() : posting.amount(),
                account.getCurrency(), status, card, payment.getPlatform(), payment.getPayeeName(), payment.getDescription(),
                payment.getCreatedAt(), posting == null ? Long.MAX_VALUE : posting.id(), payment.getBankCardId());
    }

    // Fineract SavingsAccountTransactionType. Holds and releases do not move money.
    private static String direction(int type) {
        return switch (type) {
            case 1, 3, 8 -> "in"; // Deposit, interest, dividend
            case 2, 4, 5, 7, 17, 18 -> "out"; // Withdrawal, fees, overdraft interest, withholding tax
            default -> null;
        };
    }
}

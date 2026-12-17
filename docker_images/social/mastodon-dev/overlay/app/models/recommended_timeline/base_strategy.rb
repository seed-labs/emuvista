# frozen_string_literal: true

# EmuVista: interface and shared candidate posts for recommended timeline
# strategies. Subclasses implement #statuses(limit:, offset:).
class RecommendedTimeline::BaseStrategy
  # Only posts from this many recent days are candidates.
  WINDOW_DAYS = ENV.fetch('RECOMMENDED_TIMELINE_WINDOW_DAYS', '30').to_i

  attr_reader :account, :seed, :name

  def initialize(account, seed: nil, name: nil)
    @account = account
    @seed = seed
    @name = name
  end

  # @param limit [Integer] number of statuses to return
  # @param offset [Integer] number of statuses to skip
  # @return [ActiveRecord::Relation, Array<Status>] statuses in recommendation order
  def statuses(limit:, offset: 0)
    raise NotImplementedError, "#{self.class} must implement #statuses(limit:, offset:)"
  end

  # Whether more posts follow the given position, or nil when the strategy
  # cannot tell; the controller then assumes so after a full page.
  def more_after?(_position)
    nil
  end

  # What the impression log records about a served status besides who saw it
  # and when: sources, in_network, score, rank_score, features, probabilities
  # and its position in the ranked list. Strategies without them give none.
  def impression_details(_status)
    {}
  end

  protected

  # Public, top-level posts newer than `since` that the account may see,
  # filtered the way Mastodon filters its public timeline (blocks, mutes,
  # domain blocks, suspended and silenced authors, chosen languages), without
  # the account's own posts.
  def candidates(since: WINDOW_DAYS.days.ago)
    scope = Status.public_visibility.joins(:account).merge(Account.without_suspended.without_silenced)
    scope.merge!(Status.without_replies)
    scope.merge!(Status.without_reblogs)
    scope.merge!(Status.not_excluded_by_account(account))
    scope.merge!(Status.not_domain_blocked_by_account(account))
    scope.merge!(Status.where(language: account.chosen_languages)) if account.chosen_languages.present?
    scope.where(Status.arel_table[:id].gt(Mastodon::Snowflake.id_at(since, with_random: false)))
         .where.not(account_id: account.id)
  end
end

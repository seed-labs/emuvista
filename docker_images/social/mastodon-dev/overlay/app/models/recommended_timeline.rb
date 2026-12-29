# frozen_string_literal: true

# EmuVista: chooses and orders posts for an account's recommended timeline,
# and logs what it serves in emuvista_impressions.
#
# Each strategy is a subclass of RecommendedTimeline::BaseStrategy that
# implements #statuses(limit:, offset:). To add one, create its class in
# app/models/recommended_timeline/ and register its name in .strategies.
class RecommendedTimeline
  # Strategy for requests that do not name one.
  DEFAULT_STRATEGY = ENV.fetch('RECOMMENDED_TIMELINE_DEFAULT_STRATEGY', 'random')

  # Seeds are returned in a response header and in page links.
  SEED_FORMAT = /\A[0-9A-Za-z_-]{1,64}\z/

  # Every variant in config/emuvista/for_you.yml is a strategy name of its own.
  def self.strategies
    {
      'random' => RecommendedTimeline::RandomStrategy,
      'popularity' => RecommendedTimeline::PopularityStrategy,
    }.merge(RecommendedTimeline::ForYou::Configuration.variant_names.index_with { RecommendedTimeline::ForYouStrategy })
  end

  # Strategy for an account whose request names none. Per-account
  # assignments, for example for experiments, belong here.
  def self.default_strategy_for(_account)
    DEFAULT_STRATEGY
  end

  attr_reader :strategy_name

  delegate :seed, :more_after?, to: :@strategy

  def initialize(account, strategy: nil, seed: nil)
    @account = account
    @strategy_name = (strategy.presence || self.class.default_strategy_for(account)).to_s.first(64)
    strategy_class = self.class.strategies[@strategy_name]
    raise Mastodon::ValidationError, "Unknown recommendation strategy '#{@strategy_name}'; available: #{self.class.strategies.keys.join(', ')}" if strategy_class.nil?
    raise Mastodon::ValidationError, 'A recommendation seed has 1 to 64 letters, digits, "_" or "-"' if seed.present? && !SEED_FORMAT.match?(seed.to_s)

    @strategy = strategy_class.new(account, seed: seed.presence&.to_s, name: @strategy_name)
  end

  # @return [ActiveRecord::Relation, Array<Status>] statuses in recommendation order
  def statuses(limit:, offset: 0)
    @strategy.statuses(limit: limit, offset: offset)
  end

  # Records the served statuses, in the order served, in the impression log.
  def log_impressions(statuses, offset:)
    return if statuses.empty?

    now = Time.now.utc
    rows = statuses.each_with_index.map do |status, index|
      details = @strategy.impression_details(status)
      {
        account_id: @account.id,
        status_id: status.id,
        author_id: status.account_id,
        strategy: strategy_name,
        session_id: seed,
        position: details.fetch(:position, offset + index),
        sources: details.fetch(:sources, []),
        in_network: details[:in_network],
        score: details[:score],
        rank_score: details[:rank_score],
        features: details[:features],
        probabilities: details[:probabilities],
        created_at: now,
      }
    end

    Emuvista::Impression.insert_all!(rows)
  end
end

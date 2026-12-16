# frozen_string_literal: true

# EmuVista: a For You timeline built like the open-source recommenders of X
# (2023 and 2026) and Bluesky. Several sources propose candidate posts; after
# filters, each candidate gets features, a probability for each action (like,
# boost, reply, author reply, profile open, thread open, negative feedback,
# report) and a score that weighs them with X's published weights; reranking
# then spreads authors out, discounts out-of-network posts and boosts new
# authors. Settings, and the variants that are strategy names of their own,
# are in config/emuvista/for_you.yml.
#
# The ranked list is built once per session (the seed) and cached, so pages
# neither repeat nor skip posts; a request without a seed starts a session.
class RecommendedTimeline::ForYouStrategy < RecommendedTimeline::BaseStrategy
  def initialize(account, seed: nil, name: 'for_you')
    super(account, seed: seed.presence || SecureRandom.hex(8), name: name)
  end

  def statuses(limit:, offset: 0)
    page = ranking.drop(offset).first(limit)
    visible = page_scope.where(id: page.map(&:status_id)).index_by(&:id)
    @served = {}

    # Posts can leave the scope after the list was built (deleted, author
    # blocked or muted); they are skipped.
    page.each_with_index.filter_map do |candidate, index|
      status = visible[candidate.status_id]
      next if status.nil?

      @served[status.id] = candidate.log_details.merge(position: offset + index)
      status
    end
  end

  def more_after?(position)
    ranking.size > position
  end

  def impression_details(status)
    @served&.fetch(status.id, nil) || {}
  end

  # A new ranked list, neither cached nor logged.
  def build_ranking
    RecommendedTimeline::ForYou::Pipeline.new(account, configuration, scope: page_scope, seed: seed).run
  end

  private

  def configuration
    @configuration ||= RecommendedTimeline::ForYou::Configuration.for(name)
  end

  def ranking
    @ranking ||= RecommendedTimeline::ForYou::SessionCache.new(name, account.id, seed, ttl: configuration.session_ttl).fetch { build_ranking }
  end

  def page_scope
    candidates(since: configuration.window_days.days.ago)
  end
end

# frozen_string_literal: true

# EmuVista: builds one for_you ranked list for an account (steps 1 to 7):
# viewer context, candidate sources, filters, features, scores and reranking.
# It neither caches nor logs, so it can also explain a ranking
# (rake emuvista:for_you:explain).
class RecommendedTimeline::ForYou::Pipeline
  attr_reader :account, :configuration, :scope, :viewer

  # scope: the strategy's candidate posts (visibility, blocks, mutes, window, ...)
  def initialize(account, configuration, scope:, seed:, now: Time.now.utc)
    @account = account
    @configuration = configuration
    @scope = scope
    @seed = seed.to_s
    @viewer = RecommendedTimeline::ForYou::ViewerContext.new(account, configuration, now: now)
  end

  def run
    found = RecommendedTimeline::ForYou::Sources.new(viewer, configuration, scope).collect
    candidates = filter(load_candidates(found))
    RecommendedTimeline::ForYou::Features.new(viewer, configuration).apply(candidates)
    candidates = filter_social_proof(candidates)
    RecommendedTimeline::ForYou::Scorer.from(configuration).apply(candidates)
    rerank(candidates)
  end

  private

  # Keeps the found posts that are in the strategy's scope, with their counters.
  def load_candidates(found)
    return [] if found.empty?

    rows = scope.where(id: found.keys).left_joins(:status_stat).reorder(nil).pluck(
      'statuses.id', 'statuses.account_id', 'statuses.created_at',
      Arel.sql('COALESCE(status_stats.favourites_count, 0)'),
      Arel.sql('COALESCE(status_stats.reblogs_count, 0)'),
      Arel.sql('COALESCE(status_stats.replies_count, 0)')
    )

    rows.map do |id, author_id, created_at, favourites, reblogs, replies|
      scores = found[id]
      RecommendedTimeline::ForYou::Candidate.new(
        status_id: id, author_id: author_id, created_at: created_at,
        favourites_count: favourites, reblogs_count: reblogs, replies_count: replies,
        sources: RecommendedTimeline::ForYou::Sources::NAMES & scores.keys, source_scores: scores
      )
    end
  end

  # Step 3: posts the viewer engaged with, posts by authors they reported,
  # and posts that match their keyword filters.
  def filter(candidates)
    if configuration.filter(:exclude_engaged)
      engaged = viewer.engaged_ids(candidates.map(&:status_id))
      candidates = candidates.reject { |candidate| engaged.include?(candidate.status_id) }
    end

    if configuration.filter(:exclude_reported_authors)
      candidates = candidates.reject { |candidate| viewer.reported_author_ids.include?(candidate.author_id) }
    end

    filter_keywords(candidates)
  end

  def filter_keywords(candidates)
    filters = viewer.keyword_filters
    return candidates if filters.empty? || candidates.empty?

    statuses = Status.where(id: candidates.map(&:status_id)).includes(:preloadable_poll, :media_attachments).index_by(&:id)
    candidates.reject do |candidate|
      status = statuses[candidate.status_id]
      status.nil? || CustomFilter.apply_cached_filters(filters, status).any?
    end
  end

  def filter_social_proof(candidates)
    return candidates unless configuration.filter(:require_social_proof_out_of_network)

    candidates.select { |candidate| candidate.in_network || candidate.social_proof_count.positive? }
  end

  # Step 7. Posts served lately come after the new ones, and only when too
  # few new ones are left and backfill_served is on.
  def rerank(candidates)
    reranker = RecommendedTimeline::ForYou::Reranker.from(configuration, random: Random.new(Zlib.crc32(@seed)))
    fresh, served = candidates.partition { |candidate| !viewer.served?(candidate.status_id) }
    ranked = reranker.rerank(fresh)
    room = configuration.session_size - ranked.size
    return ranked unless room.positive? && served.any? && configuration.filter(:backfill_served)

    ranked + reranker.rerank(served, limit: room).each { |candidate| candidate.sources = candidate.sources + ['backfill'] }
  end
end

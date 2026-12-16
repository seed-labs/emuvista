# frozen_string_literal: true

# EmuVista: step 2 of the for_you pipeline. Each source proposes posts with a
# score of its own; a post may come from several sources. Every source can be
# turned off and capped in the settings. Posts outside the strategy's
# candidate scope (other visibility, blocked authors, ...) are dropped later.
class RecommendedTimeline::ForYou::Sources
  include RecommendedTimeline::ForYou::Sql

  NAMES = %w(in_network co_engagement social_proof tags popular).freeze

  # Posts liked by the weighted co-likers, scored by the sum of their weights.
  CO_ENGAGEMENT_SQL = <<~SQL.squish
    SELECT f.status_id, SUM(w.weight) AS score
    FROM favourites f
    JOIN unnest(ARRAY[:liker_ids]::bigint[], ARRAY[:weights]::float8[]) AS w(account_id, weight) ON w.account_id = f.account_id
    WHERE f.created_at > :since AND f.status_id > :min_status_id
    GROUP BY f.status_id
    ORDER BY score DESC, f.status_id DESC
    LIMIT :limit
  SQL

  # Posts liked or boosted by followed accounts, scored by how many of them.
  SOCIAL_PROOF_SQL = <<~SQL.squish
    SELECT status_id, COUNT(DISTINCT account_id) AS accounts
    FROM (
      SELECT f.status_id, f.account_id
      FROM favourites f JOIN follows fo ON fo.target_account_id = f.account_id AND fo.account_id = :account_id
      WHERE f.created_at > :since AND f.status_id > :min_status_id
      UNION ALL
      SELECT s.reblog_of_id, s.account_id
      FROM statuses s JOIN follows fo ON fo.target_account_id = s.account_id AND fo.account_id = :account_id
      WHERE s.reblog_of_id > :min_status_id AND s.id > :since_id AND s.deleted_at IS NULL
    ) engaged
    GROUP BY status_id
    ORDER BY accounts DESC, status_id DESC
    LIMIT :limit
  SQL

  # Posts with the viewer's tags, scored by the sum of the tags' weights.
  TAGS_SQL = <<~SQL.squish
    SELECT st.status_id, SUM(w.weight) AS score
    FROM statuses_tags st
    JOIN unnest(ARRAY[:tag_ids]::bigint[], ARRAY[:weights]::float8[]) AS w(tag_id, weight) ON w.tag_id = st.tag_id
    WHERE st.status_id > :min_status_id
    GROUP BY st.status_id
    ORDER BY score DESC, st.status_id DESC
    LIMIT :limit
  SQL

  # The popularity strategy's score: engagement per age. Computed in float8,
  # which is about ten times faster than PostgreSQL's numeric type here.
  POPULARITY_SQL = <<~SQL.squish
    (COALESCE(status_stats.favourites_count, 0) + 2 * COALESCE(status_stats.reblogs_count, 0) + COALESCE(status_stats.replies_count, 0))::float8
    / POWER(GREATEST(EXTRACT(EPOCH FROM (now() - statuses.created_at))::float8 / 3600.0, 0) + 2, #{RecommendedTimeline::PopularityStrategy::GRAVITY})
  SQL

  attr_reader :viewer, :configuration, :scope

  def initialize(viewer, configuration, scope)
    @viewer = viewer
    @configuration = configuration
    @scope = scope
  end

  # status id => { source name => score }
  def collect
    found = Hash.new { |hash, id| hash[id] = {} }

    NAMES.each do |name|
      settings = configuration.source(name)
      next unless settings['enabled']

      public_send(name, settings.fetch('limit').to_i).each { |status_id, score| found[status_id][name] = score }
    end

    found
  end

  # Newest posts by followed accounts.
  def in_network(limit)
    scope.where(account_id: Follow.where(account_id: viewer.account_id).select(:target_account_id))
         .reorder(id: :desc).limit(limit).pluck(:id).index_with(1.0)
  end

  def co_engagement(limit)
    likers = viewer.co_likers
    return {} if likers.empty?

    select_hash(CO_ENGAGEMENT_SQL, liker_ids: likers.keys, weights: likers.values,
                                   since: viewer.signal_since, min_status_id: viewer.min_status_id, limit: limit)
  end

  def social_proof(limit)
    select_hash(SOCIAL_PROOF_SQL, account_id: viewer.account_id, since: viewer.signal_since,
                                  since_id: viewer.signal_min_status_id, min_status_id: viewer.min_status_id, limit: limit)
  end

  def tags(limit)
    weights = viewer.tag_weights
    return {} if weights.empty?

    select_hash(TAGS_SQL, tag_ids: weights.keys, weights: weights.values, min_status_id: viewer.min_status_id, limit: limit)
  end

  # The highest popularity scores among the newest max_candidates posts, so
  # that the cost stays flat however many posts the window holds.
  def popular(limit)
    newest = scope.reorder(id: :desc).limit(configuration.source(:popular).fetch('max_candidates', 5000).to_i).select(:id)
    score = Arel.sql(POPULARITY_SQL)
    scope.where(id: newest).left_joins(:status_stat).reorder(Arel.sql("#{POPULARITY_SQL} DESC, statuses.id DESC"))
         .limit(limit).pluck(:id, score).to_h { |id, value| [id, value.to_f] }
  end
end

# frozen_string_literal: true

# EmuVista: step 4 of the for_you pipeline. Loads what each candidate's
# features need, then sets the features, which the scorer combines and the
# impression log records. Counts and scores enter as log(1 + x).
class RecommendedTimeline::ForYou::Features
  include RecommendedTimeline::ForYou::Sql

  NAMES = %w(affinity in_network author_follows_viewer social_proof co_engagement tag_match
             favourites reblogs replies velocity age_hours author_negative_rate).freeze

  # status id => number of followed accounts that liked or boosted it.
  SOCIAL_PROOF_SQL = <<~SQL.squish
    SELECT status_id, COUNT(DISTINCT account_id)
    FROM (
      SELECT f.status_id, f.account_id
      FROM favourites f JOIN follows fo ON fo.target_account_id = f.account_id AND fo.account_id = :account_id
      WHERE f.status_id IN (:ids)
      UNION ALL
      SELECT s.reblog_of_id, s.account_id
      FROM statuses s JOIN follows fo ON fo.target_account_id = s.account_id AND fo.account_id = :account_id
      WHERE s.reblog_of_id IN (:ids) AND s.deleted_at IS NULL
    ) engaged
    GROUP BY status_id
  SQL

  # status id => sum of the weights of the co-likers who liked it.
  CO_ENGAGEMENT_SQL = <<~SQL.squish
    SELECT f.status_id, SUM(w.weight)
    FROM favourites f
    JOIN unnest(ARRAY[:liker_ids]::bigint[], ARRAY[:weights]::float8[]) AS w(account_id, weight) ON w.account_id = f.account_id
    WHERE f.status_id IN (:ids)
    GROUP BY f.status_id
  SQL

  # status id => sum of the viewer's weights of its tags.
  TAG_MATCH_SQL = <<~SQL.squish
    SELECT st.status_id, SUM(w.weight)
    FROM statuses_tags st
    JOIN unnest(ARRAY[:tag_ids]::bigint[], ARRAY[:weights]::float8[]) AS w(tag_id, weight) ON w.tag_id = st.tag_id
    WHERE st.status_id IN (:ids)
    GROUP BY st.status_id
  SQL

  # author id => accounts that muted, blocked, reported or unfollowed the author.
  NEGATIVE_SQL = <<~SQL.squish
    SELECT target_account_id, COUNT(DISTINCT account_id)
    FROM (
      SELECT account_id, target_account_id FROM mutes WHERE target_account_id IN (:author_ids)
      UNION ALL
      SELECT account_id, target_account_id FROM blocks WHERE target_account_id IN (:author_ids)
      UNION ALL
      SELECT account_id, target_account_id FROM reports WHERE target_account_id IN (:author_ids) AND created_at > :since
      UNION ALL
      SELECT account_id, target_account_id FROM emuvista_events
      WHERE event_type = 'unfollow' AND target_account_id IN (:author_ids) AND created_at > :since
    ) pushed_back
    GROUP BY target_account_id
  SQL

  # The feature vector of one candidate from its signals. Kept separate from
  # the queries so that it can be tested and reproduced on its own.
  def self.vector(affinity:, in_network:, author_follows_viewer:, social_proof_count:, co_engagement:, tag_match:,
                  favourites:, reblogs:, replies:, age_hours:, negative_accounts:, followers:, negative_smoothing:)
    age_hours = [age_hours, 0.0].max
    engagement = favourites + (2 * reblogs) + replies
    log1p = ->(value) { Math.log(1.0 + value) }

    {
      'affinity' => log1p.call(affinity),
      'in_network' => in_network ? 1.0 : 0.0,
      'author_follows_viewer' => author_follows_viewer ? 1.0 : 0.0,
      'social_proof' => log1p.call(social_proof_count),
      'co_engagement' => log1p.call(co_engagement),
      'tag_match' => log1p.call(tag_match),
      'favourites' => log1p.call(favourites),
      'reblogs' => log1p.call(reblogs),
      'replies' => log1p.call(replies),
      'velocity' => log1p.call(engagement / (age_hours + 2.0)),
      'age_hours' => age_hours,
      'author_negative_rate' => negative_accounts.to_f / (followers + negative_smoothing),
    }.transform_values { |value| value.round(6) }
  end

  attr_reader :viewer, :configuration

  def initialize(viewer, configuration)
    @viewer = viewer
    @configuration = configuration
  end

  def apply(candidates)
    return candidates if candidates.empty?

    ids = candidates.map(&:status_id)
    author_ids = candidates.map(&:author_id).uniq
    social_proof = social_proof_counts(ids)
    co_engagement = co_engagement_scores(ids)
    tag_match = tag_match_scores(ids)
    negative = negative_counts(author_ids)
    followers = AccountStat.where(account_id: author_ids).pluck(:account_id, :followers_count).to_h
    following_viewer = Follow.where(account_id: author_ids, target_account_id: viewer.account_id).pluck(:account_id).to_set
    impressions = author_impressions(author_ids)
    smoothing = configuration.dig(:negative_smoothing).to_f

    candidates.each do |candidate|
      candidate.in_network = viewer.following?(candidate.author_id)
      candidate.social_proof_count = social_proof.fetch(candidate.status_id, 0).to_i
      candidate.author_impressions = impressions.fetch(candidate.author_id, 0)
      candidate.features = self.class.vector(
        affinity: viewer.affinity(candidate.author_id),
        in_network: candidate.in_network,
        author_follows_viewer: following_viewer.include?(candidate.author_id),
        social_proof_count: candidate.social_proof_count,
        co_engagement: co_engagement.fetch(candidate.status_id, 0.0),
        tag_match: tag_match.fetch(candidate.status_id, 0.0),
        favourites: candidate.favourites_count,
        reblogs: candidate.reblogs_count,
        replies: candidate.replies_count,
        age_hours: (viewer.now - candidate.created_at) / 3600.0,
        negative_accounts: negative.fetch(candidate.author_id, 0),
        followers: followers.fetch(candidate.author_id, 0),
        negative_smoothing: smoothing
      )
    end
  end

  private

  def social_proof_counts(ids)
    select_hash(SOCIAL_PROOF_SQL, account_id: viewer.account_id, ids: ids)
  end

  def co_engagement_scores(ids)
    likers = viewer.co_likers
    return {} if likers.empty?

    select_hash(CO_ENGAGEMENT_SQL, liker_ids: likers.keys, weights: likers.values, ids: ids)
  end

  def tag_match_scores(ids)
    weights = viewer.tag_weights
    return {} if weights.empty?

    select_hash(TAG_MATCH_SQL, tag_ids: weights.keys, weights: weights.values, ids: ids)
  end

  def negative_counts(author_ids)
    select_hash(NEGATIVE_SQL, author_ids: author_ids, since: viewer.signal_since)
  end

  # author id => times their posts were served to anyone lately.
  def author_impressions(author_ids)
    since = viewer.now - configuration.dig(:new_author_days).to_f.days
    Emuvista::Impression.where(author_id: author_ids, created_at: since..).group(:author_id).count
  end
end

# frozen_string_literal: true

# EmuVista: step 1 of the for_you pipeline. What the ranking needs to know
# about the viewer: whom they follow, how close they are to each author, which
# tags interest them, who likes the same posts, what they were served lately,
# and their reports and keyword filters. Each part is loaded once, when first
# needed.
class RecommendedTimeline::ForYou::ViewerContext
  include RecommendedTimeline::ForYou::Sql

  # author id => the viewer's weighted interactions with the author, each
  # halved every half_life days (X's Real Graph, simplified).
  AFFINITY_SQL = <<~SQL.squish
    SELECT author_id,
           SUM(weight * EXP(-LN(2) * EXTRACT(EPOCH FROM (CAST(:now AS timestamp) - acted_at))::float8 / (86400.0 * :half_life)))
    FROM (
      SELECT s.account_id AS author_id, f.created_at AS acted_at, :like AS weight
      FROM favourites f JOIN statuses s ON s.id = f.status_id
      WHERE f.account_id = :account_id AND f.created_at > :since
      UNION ALL
      SELECT original.account_id, s.created_at, :reblog
      FROM statuses s JOIN statuses original ON original.id = s.reblog_of_id
      WHERE s.account_id = :account_id AND s.id > :since_id AND s.deleted_at IS NULL
      UNION ALL
      SELECT s.in_reply_to_account_id, s.created_at, :reply
      FROM statuses s
      WHERE s.account_id = :account_id AND s.in_reply_to_account_id IS NOT NULL AND s.id > :since_id AND s.deleted_at IS NULL
      UNION ALL
      SELECT s.account_id, b.created_at, :bookmark
      FROM bookmarks b JOIN statuses s ON s.id = b.status_id
      WHERE b.account_id = :account_id AND b.created_at > :since
      UNION ALL
      SELECT e.target_account_id, e.created_at, CASE e.event_type WHEN 'status_context' THEN :status_context ELSE :profile_open END
      FROM emuvista_events e
      WHERE e.account_id = :account_id AND e.event_type IN ('status_context', 'profile_open')
        AND e.target_account_id IS NOT NULL AND e.created_at > :since
    ) interactions
    WHERE author_id <> :account_id
    GROUP BY author_id
  SQL

  # tag id => interest: a followed tag counts :followed, and every signal
  # counts 1.0 (own posts, and posts liked, boosted or replied to).
  TAG_WEIGHTS_SQL = <<~SQL.squish
    SELECT tag_id, SUM(weight) AS weight
    FROM (
      SELECT tag_id, :followed AS weight FROM tag_follows WHERE account_id = :account_id
      UNION ALL
      SELECT st.tag_id, 1.0 FROM favourites f JOIN statuses_tags st ON st.status_id = f.status_id
      WHERE f.account_id = :account_id AND f.created_at > :since
      UNION ALL
      SELECT st.tag_id, 1.0 FROM statuses s JOIN statuses_tags st ON st.status_id = s.id
      WHERE s.account_id = :account_id AND s.reblog_of_id IS NULL AND s.id > :since_id AND s.deleted_at IS NULL
      UNION ALL
      SELECT st.tag_id, 1.0 FROM statuses s JOIN statuses_tags st ON st.status_id = s.reblog_of_id
      WHERE s.account_id = :account_id AND s.id > :since_id AND s.deleted_at IS NULL
      UNION ALL
      SELECT st.tag_id, 1.0 FROM statuses s JOIN statuses_tags st ON st.status_id = s.in_reply_to_id
      WHERE s.account_id = :account_id AND s.id > :since_id AND s.deleted_at IS NULL
    ) interests
    GROUP BY tag_id
    ORDER BY weight DESC, tag_id
    LIMIT :max_tags
  SQL

  # liker account id => weight, as in Bluesky's For You: accounts that liked
  # the posts of the viewer's recent likes, weighted by the number of shared
  # likes divided by their own number of likes to the power alpha.
  CO_LIKERS_SQL = <<~SQL.squish
    WITH my_likes AS (
      SELECT status_id FROM favourites
      WHERE account_id = :account_id AND created_at > :since
      ORDER BY id DESC
      LIMIT :my_likes
    ),
    shared AS (
      SELECT f.account_id, COUNT(*) AS shared_likes
      FROM favourites f JOIN my_likes m ON m.status_id = f.status_id
      WHERE f.account_id <> :account_id
      GROUP BY f.account_id
    )
    SELECT shared.account_id, shared.shared_likes / POWER(GREATEST(totals.likes, 1)::float8, :alpha) AS weight
    FROM shared
    CROSS JOIN LATERAL (
      SELECT COUNT(*) AS likes FROM favourites f
      WHERE f.account_id = shared.account_id AND f.created_at > :since
    ) totals
    ORDER BY weight DESC, shared.account_id
    LIMIT :co_likers
  SQL

  # Of :ids, the posts the viewer liked, boosted, replied to or bookmarked.
  ENGAGED_SQL = <<~SQL.squish
    SELECT status_id FROM favourites WHERE account_id = :account_id AND status_id IN (:ids)
    UNION
    SELECT reblog_of_id FROM statuses WHERE account_id = :account_id AND reblog_of_id IN (:ids) AND deleted_at IS NULL
    UNION
    SELECT in_reply_to_id FROM statuses WHERE account_id = :account_id AND in_reply_to_id IN (:ids) AND deleted_at IS NULL
    UNION
    SELECT status_id FROM bookmarks WHERE account_id = :account_id AND status_id IN (:ids)
  SQL

  attr_reader :account, :configuration, :now

  def initialize(account, configuration, now: Time.now.utc)
    @account = account
    @configuration = configuration
    @now = now
  end

  def account_id
    account.id
  end

  # Candidate posts are newer than window_since, signals newer than signal_since.
  def window_since
    now - configuration.window_days.days
  end

  def signal_since
    now - configuration.signal_days.days
  end

  # Status ids are Snowflakes, so a time bounds them too.
  def min_status_id
    Mastodon::Snowflake.id_at(window_since, with_random: false)
  end

  def signal_min_status_id
    Mastodon::Snowflake.id_at(signal_since, with_random: false)
  end

  def following_ids
    @following_ids ||= Follow.where(account_id: account_id).pluck(:target_account_id).to_set
  end

  def following?(author_id)
    following_ids.include?(author_id)
  end

  def affinity(author_id)
    affinities.fetch(author_id, 0.0)
  end

  def affinities
    @affinities ||= begin
      weights = configuration.dig(:affinity)
      select_hash(AFFINITY_SQL,
                  account_id: account_id, now: now, since: signal_since, since_id: signal_min_status_id,
                  half_life: weights.fetch('half_life_days').to_f,
                  like: weights.fetch('like').to_f, reblog: weights.fetch('reblog').to_f,
                  reply: weights.fetch('reply').to_f, bookmark: weights.fetch('bookmark').to_f,
                  status_context: weights.fetch('status_context').to_f, profile_open: weights.fetch('profile_open').to_f)
    end
  end

  def tag_weights
    @tag_weights ||= begin
      settings = configuration.source(:tags)
      select_hash(TAG_WEIGHTS_SQL,
                  account_id: account_id, since: signal_since, since_id: signal_min_status_id,
                  followed: settings.fetch('followed_tag_weight', 1.0).to_f, max_tags: settings.fetch('max_tags', 50).to_i)
    end
  end

  def co_likers
    @co_likers ||= begin
      settings = configuration.source(:co_engagement)
      select_hash(CO_LIKERS_SQL,
                  account_id: account_id, since: signal_since,
                  my_likes: settings.fetch('my_likes', 200).to_i, co_likers: settings.fetch('co_likers', 100).to_i,
                  alpha: settings.fetch('alpha', 0.5).to_f)
    end
  end

  def served_ids
    @served_ids ||= begin
      hours = configuration.filter(:served_hours).to_f
      if hours.positive?
        Emuvista::Impression.where(account_id: account_id, created_at: (now - hours.hours)..).distinct.pluck(:status_id).to_set
      else
        Set.new
      end
    end
  end

  def served?(status_id)
    served_ids.include?(status_id)
  end

  def reported_author_ids
    @reported_author_ids ||= Report.where(account_id: account_id).distinct.pluck(:target_account_id).to_set
  end

  def engaged_ids(status_ids)
    return Set.new if status_ids.empty?

    select_rows(ENGAGED_SQL, account_id: account_id, ids: status_ids).map { |(id)| id.to_i }.to_set
  end

  # The viewer's keyword and post filters that apply to this timeline.
  def keyword_filters
    @keyword_filters ||= begin
      contexts = Array(configuration.filter(:keyword_filter_contexts))
      CustomFilter.cached_filters_for(account_id).select { |filter, _| filter.context.intersect?(contexts) }
    end
  end
end

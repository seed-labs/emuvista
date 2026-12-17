# frozen_string_literal: true

# EmuVista: ranks the candidate posts by engagement per age, in the style of
# Hacker News: (favourites + 2 x boosts + replies) / (hours since posting + 2)
# ** GRAVITY. More interactions move a post up and age moves it down. Posts
# with equal scores, such as those without interactions, come newest first.
# Scores are computed for each request.
class RecommendedTimeline::PopularityStrategy < RecommendedTimeline::BaseStrategy
  # How fast a post's score falls as it gets older.
  GRAVITY = 1.5

  # Only this many of the newest candidates are ranked, so that requests stay
  # fast however many posts the candidate window holds.
  MAX_CANDIDATES = 1000

  def statuses(limit:, offset: 0)
    now = Time.now.utc
    posts = candidates.reorder(id: :desc).limit(MAX_CANDIDATES).includes(:status_stat).to_a
    ranked = posts.sort_by { |status| [-score(status, now), -status.id] }
    ranked.drop(offset).first(limit)
  end

  private

  def score(status, now)
    hours = [(now - status.created_at) / 3600.0, 0].max
    engagement = status.favourites_count + (2 * status.reblogs_count) + status.replies_count
    engagement / ((hours + 2)**GRAVITY)
  end
end

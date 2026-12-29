# frozen_string_literal: true

# EmuVista: a timeline whose posts are chosen and ordered by a switchable
# recommendation strategy, for example
#   GET /api/v1/timelines/recommended?strategy=for_you
# It returns Status entities like the other timelines. Ranked results are
# paginated by offset, as in the trends API, and every page link keeps the
# strategy and seed so that pages share one order. Every served post is
# recorded in emuvista_impressions.
class Api::V1::Timelines::RecommendedController < Api::V1::Timelines::BaseController
  before_action -> { doorkeeper_authorize! :read, :'read:statuses' }
  before_action :require_user!
  before_action :require_valid_pagination_options!

  PERMITTED_PARAMS = %i(strategy seed limit offset).freeze

  def show
    with_read_replica do
      @statuses = preload_collection(recommendations.statuses(limit: page_limit, offset: page_offset), Status)
      @relationships = StatusRelationshipsPresenter.new(@statuses, current_account.id)
    end

    recommendations.log_impressions(@statuses, offset: page_offset)

    response.headers['X-Recommendation-Strategy'] = recommendations.strategy_name
    response.headers['X-Recommendation-Seed'] = recommendations.seed if recommendations.seed

    render json: @statuses, each_serializer: REST::StatusSerializer, relationships: @relationships
  end

  private

  def recommendations
    @recommendations ||= RecommendedTimeline.new(current_account, strategy: params[:strategy], seed: params[:seed])
  end

  def page_limit
    limit_param(DEFAULT_STATUSES_LIMIT)
  end

  def page_offset
    params[:offset].to_i
  end

  def next_path
    api_v1_timelines_recommended_url(page_params(page_offset + page_limit)) if more_after_page?
  end

  def prev_path
    api_v1_timelines_recommended_url(page_params([page_offset - page_limit, 0].max)) if page_offset.positive?
  end

  # Strategies that know their list length say whether it goes on; for the
  # others, a full page suggests that it does.
  def more_after_page?
    more = recommendations.more_after?(page_offset + page_limit)
    more.nil? ? @statuses.size == page_limit : more
  end

  def page_params(offset)
    { strategy: recommendations.strategy_name, seed: recommendations.seed, limit: params[:limit], offset: offset }.compact
  end
end

# frozen_string_literal: true

# EmuVista: GET /api/v1/timelines/recommended. The route is prepended so that
# the catch-all route at the end of config/routes.rb cannot shadow it.
Rails.application.routes.prepend do
  get '/api/v1/timelines/recommended',
      to: 'api/v1/timelines/recommended#show',
      as: :api_v1_timelines_recommended,
      format: false
end

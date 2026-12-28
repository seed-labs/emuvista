# Historical principals have no directory login. Current employees may read the projects.
module CompanyHistory
  def self.projects(viewers, role)
    marker = '/var/openproject/assets/.cz-history-v1'
    return if File.exist?(marker)
    read = ->(name) { JSON.parse(File.read(File.join(__dir__, name + '.json'))) }
    ActiveRecord::Base.transaction do
      authors = read.call('employees').to_h do |p|
        user = User.find_or_initialize_by(login: p.fetch('id').downcase)
        if user.new_record?
          user.assign_attributes(firstname: p.fetch('firstName'), lastname: p.fetch('lastName'),
                                 mail: p.fetch('email'), status: :locked)
          user.save!
        end
        [p.fetch('id'), user]
      end
      projects = read.call('projects').each_with_index.map do |name, i|
        project = Project.find_or_create_by!(identifier: "cz-history-#{i + 1}") do |record|
          record.assign_attributes(name: name, workspace_type: 'project', public: false)
        end
        project.enabled_module_names = ['work_package_tracking']
        if project.project_types.empty?
          Type.find_each { |type| project.project_types.create!(type: type) }
        end
        viewers.each do |person|
          user = User.find_by!(login: person.fetch('id').downcase)
          member = Member.find_or_initialize_by(project: project, principal: user)
          if member.new_record?
            member.roles = [role]
            member.save!
          end
        end
        project
      end
      read.call('tasks').each do |t|
        project = projects.fetch(t.fetch('project'))
        next if WorkPackage.exists?(project: project, subject: t.fetch('subject'))
        closed = t['closed']
        w = WorkPackage.new(project: project, subject: t.fetch('subject'), description: t.fetch('description'),
                            author: authors.fetch(t.fetch('author')), assigned_to: authors.fetch(t.fetch('assignee')),
                            type: project.project_types.first.type, status: Status.find_by!(is_closed: !closed.nil?),
                            due_date: t.fetch('due'), priority: IssuePriority.default,
                            created_at: Time.iso8601(t.fetch('at')), updated_at: Time.iso8601(closed || t.fetch('at')))
        w.save!
      end
    end
    File.write(marker, 'complete')
  end
end

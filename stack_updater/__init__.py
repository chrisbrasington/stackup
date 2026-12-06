"""
stack_updater: find running compose stacks, check their images for updates,
and pull/restart the ones you pick.

Modules, roughly in the order the program uses them:

    config     settings you might want to change
    models     Stack and Service, the things shown in the menu
    discovery  finds stacks and marks stopped or left-out services
    images     what we know about an image, locally and in a registry
    docker     thin wrappers around the docker CLI
    registry   asks registries about tags over their HTTP API
    cache      today's registry results, saved to disk
    checker    decides which services have updates
    menu       the interactive picker
    runner     pulls and restarts the chosen stacks
    terminal   colored output
"""
